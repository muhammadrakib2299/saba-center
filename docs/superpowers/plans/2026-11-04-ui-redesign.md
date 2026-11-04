# UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Rebuild every screen of the TG Sell frontend on one flat neutral design system, cutting duplicate controls and instructional text, with no backend change.

**Architecture:** The redesign is applied in layers: tokens and gates first (`styles.css`, two Node scripts), then the shell and shared vocabulary (`App.tsx`, `components/ui.tsx`, `components/table.tsx`), then each page in turn, each page verified on the demo instance in both themes before the next. Pure logic that the redesign introduces (tab mapping, contrast maths, the style gate, the status-strip sentence, the overlay stack) is extracted into small modules with `node --test` tests; visual work is verified by build, typecheck and screenshots.

**Tech Stack:** React 19, Vite 6, Tailwind CSS v4 (`@theme` tokens in `styles.css`), lucide-react, IBM Plex Sans/Mono (fontsource), TanStack Query 5, react-router 7, `node --test` (Node 22+, TypeScript via type stripping), Playwright MCP for screenshots, `scripts/serve_demo.py` for the demo instance.

**Spec:** `docs/superpowers/specs/2026-11-04-ui-redesign-design.md`

**Status (2026-11-04):** Tasks 1–29 done on branch `ui-redesign` and fast-forwarded into `dev`; Task 30 not built (optional, needs a new dependency). Session record: `SESSION.md`, decision D96.

## Global Constraints

- Frontend only: nothing under `app/server` changes; every request shape, confirm token and safety gate stays as it is.
- No new runtime dependency. `animejs` is removed. No new UI or charting library.
- Colours are the semantic tokens in `styles.css` only. Forbidden in `app/web/src/**`: hex literals, `gradient`, Tailwind palette names (`slate-`, `gray-`, `emerald-`, `amber-`, `purple-`, `cyan-`, `blue-`, `rose-`, `teal-`, `white/`, `black/`), `text-[`, `rounded-[`, `animate-pulse`, `animate-ping`, the `uppercase` utility, `h-screen`/`w-screen`, native `title=` in `.tsx`. Enforced by `app/web/scripts/style-gate.mjs` (Task 2) with a shrinking allow-list that must be empty by Task 29.
- Every text token on every surface ≥ 4.5:1 in both themes, enforced by `app/web/scripts/check-contrast.mjs` (Task 1).
- Sizes: controls 28/32/36 px; rows 36 (compact 32); rail 232/56; top bar 48; status strip 24; radii 6/8/12 via `rounded-control` / `rounded-panel` / `rounded-float`; motion 120/160/220 ms `cubic-bezier(0.2, 0, 0, 1)`, `transform`/`opacity` only.
- Copy: one line per control, label and hint; sentence case except stamps; no internal identifiers or environment-variable names on the page; no emoji in chrome.
- Upper case only on `Pill` stamps.
- Gates that must stay green after every task: `npm run typecheck`, `npm run build`, `npm test`, `npm run gate` in `app/web`, and `python scripts/check.py` before each phase's last commit.
- Icons: lucide through `components/icons.tsx`, stroke 1.75. Sizes come from the container, not the call site: `Button` and `IconButton` size child SVGs to 16 px (`sm`: 14 px), `MenuItem` 14 px, `Pill` 12 px, via `[&_svg]:size-*` on the component.
- Verification uses the demo instance only (`.venv/Scripts/python.exe scripts/serve_demo.py --seed`, port 8766). Never start the real app for a look.
- Commits go on `dev`, one or more per task, with the session attribution lines.

## Review Focus

1. **A URL carrying only `?disposition=frozen` or only `?disposition=banned`** (old bookmark, the bell's link) must select the merged *Frozen & banned* tab and show only that disposition. Pinned by `inventoryTabs.test.ts` in Task 9.
2. **A buyer message containing emoji, angle brackets or a 200-line body** must render as plain text in the console and the chat drawer, never as markup, and never widen the panel. Pinned by `chat.test.ts` in Task 14.
3. **`/health` failing or slow** must make the status strip read *not answering* with no stale counts, not a green dot over old numbers. Pinned by `statusStrip.test.ts` in Task 4.
4. **Escape with two overlays open** (a menu over a modal, a tooltip over a menu) must close only the top one, and the next Escape the next. Pinned by `overlayStack.test.ts` in Task 8.
5. **A token edit that drops a pair under 4.5:1** must fail `npm test`, not ship. Pinned by `check-contrast.test.mjs` in Task 1.

Things no automated test can pin (checked by hand in the task that owns them): the Segmented bar with twelve tabs at 768 px scrolling rather than wrapping (Task 6); a 2,000-row page scrolling without the pinned columns tearing (Task 8); the tour's eleven stops each landing on a drawn anchor (Task 29).

---

## Phase 0 — tokens, gates, mark, shell

### Task 1: Contrast script and the new token values

**Files:**
- Create: `app/web/scripts/check-contrast.mjs`
- Create: `app/web/scripts/check-contrast.test.mjs`
- Modify: `app/web/src/styles.css` (the `@theme` block, the `:root` light block, the `[data-theme="dark"]` block, the `prefers-color-scheme` block, `.panel`)
- Modify: `app/web/package.json` (`test` script)

**Interfaces:**
- Produces: `contrast(hexA: string, hexB: string): number`; `readThemes(cssText: string): { light: Record<string,string>, dark: Record<string,string> }` (keys without the `--c-` prefix); `PAIRS: Array<[fg: string, bg: string]>` (exactly 52); `check(cssText: string): Array<{ theme: "light"|"dark", fg: string, bg: string, ratio: number }>` returning only failing pairs; running the file as a CLI prints failures and exits 1 when any.
- Produces: the token values of spec §2.1 and §2.2, new tokens `--c-good-line`, `--c-warn-line`, `--c-info-line`, and `@theme` entries `--radius-panel: 8px` (was 10), `--radius-float: 12px`, `--ease-out: cubic-bezier(0.2, 0, 0, 1)`; `--shadow-panel: none` in both themes (panels are flat; `--shadow-pop` and `--shadow-float` keep a soft value).

- [x] **Step 1: Write the failing tests**

```js
// app/web/scripts/check-contrast.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { check, contrast, readThemes, PAIRS } from "./check-contrast.mjs";

test("contrast of black on white is 21", () => {
  assert.equal(Math.round(contrast("#000000", "#ffffff")), 21);
});
test("contrast is symmetric and 1 for equal colours", () => {
  assert.equal(contrast("#2563EB", "#2563EB"), 1);
  assert.equal(contrast("#2563EB", "#ffffff"), contrast("#ffffff", "#2563EB"));
});
test("readThemes finds the light and dark blocks", () => {
  const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
  const themes = readThemes(css);
  assert.equal(themes.light.accent, "#2563EB");
  assert.equal(themes.dark.accent, "#7AA2FF");
});
test("every pair passes 4.5 in both themes", () => {
  const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
  assert.deepEqual(check(css), []);
  assert.equal(PAIRS.length, 52);
});
```

- [x] **Step 2: Run the tests to verify they fail**

Run (in `app/web`): `node --test scripts/check-contrast.test.mjs`
Expected: FAIL, `Cannot find module './check-contrast.mjs'`.

- [x] **Step 3: Implement `check-contrast.mjs`**

WCAG relative luminance (sRGB linearisation, 0.2126/0.7152/0.0722). `readThemes` parses every `--c-<name>: <value>;` line inside the block starting at `:root,` (light) and the block starting at `:root[data-theme="dark"]` (dark); it ignores `color-mix` and `rgba` values. `PAIRS`: each of `ink muted faint accent good warn bad info neutral` on each of `app surface raised sunken` (36); `good/good-soft`, `warn/warn-soft`, `bad/bad-soft`, `info/info-soft`, `accent/accent-soft`, `neutral/neutral-soft` (6); `accent-ink/accent`, `good-ink/good`, `warn-ink/warn`, `bad-ink/bad` (4); `rail-ink`, `rail-muted`, `rail-accent` on both `rail` and `rail-raised` (6). The CLI (run when `process.argv[1]` resolves to this file) prints `theme fg on bg = ratio` per failure.

- [x] **Step 4: Write the new token values into `styles.css`**

Replace the three colour blocks with spec §2.1 and §2.2 values (the `prefers-color-scheme` block repeats the dark values). Add the three `-line` tokens to `@theme` as `--color-good-line: var(--c-good-line)` etc., set `--radius-panel: 8px`, add `--radius-float: 12px` and `--ease-out`, set `--shadow-panel: none` in both themes, and rewrite the stylesheet's prose comment to say *cool neutral, one accent, the same family under both themes*. `--color-bad-line` becomes `var(--c-bad-line)`.

- [x] **Step 5: Run the tests; tune any failing pair**

Run: `node --test scripts/check-contrast.test.mjs`
Expected: PASS. If a pair fails, move the failing token's lightness (not its hue) until the script passes, and record the final values back into spec §2.1/§2.2 in the same commit. `warn` and `bad` text on `sunken` in the light theme are the pairs most likely to need one step darker.

- [x] **Step 6: Wire the test into `npm test`**

In `package.json`: `"test": "node --test src/**/*.test.mjs src/**/*.test.ts scripts/*.test.mjs"` and add `"contrast": "node scripts/check-contrast.mjs"`. Run `npm test` — PASS; run `npm run build` — PASS.

- [x] **Step 7: Commit**

```bash
git add app/web/scripts/check-contrast.mjs app/web/scripts/check-contrast.test.mjs app/web/src/styles.css app/web/package.json docs/superpowers/specs/2026-11-04-ui-redesign-design.md
git commit -m "feat(ui): one neutral token set under both themes, with a contrast gate"
```

### Task 2: Style gate with a shrinking allow-list

**Files:**
- Create: `app/web/scripts/style-gate.mjs`
- Create: `app/web/scripts/style-gate.test.mjs`
- Create: `app/web/scripts/style-gate-allow.txt`
- Modify: `app/web/package.json` (`gate` script), `scripts/check.py:58-63`

**Interfaces:**
- Produces: `scan(text: string, kind: "tsx" | "ts" | "css"): Array<{ line: number, rule: string, excerpt: string }>`; `RULES: Array<{ name: string, pattern: RegExp, kinds: string[] }>` for the Global Constraints list; CLI scans `src/**/*.{ts,tsx,css}`, skips files listed in `style-gate-allow.txt` (lines starting with `#` ignored), prints `file:line rule excerpt`, exits 1 on any hit outside the allow-list, and exits 1 when an allow-listed file is missing or has **no** hits — so a task that cleans or deletes a file must remove its line.

- [x] **Step 1: Write the failing tests**

```js
// app/web/scripts/style-gate.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { scan } from "./style-gate.mjs";

test("flags a hex literal, a gradient, a palette name, an arbitrary size and radius, upper case, viewport units and a native title", () => {
  const hits = scan(`<div className="bg-[#00e5ff] bg-gradient-to-r text-emerald-400 text-[9px] rounded-[7px] uppercase h-screen" title="x">`, "tsx");
  assert.deepEqual(hits.map((h) => h.rule).sort(), ["arbitrary-radius", "arbitrary-size", "gradient", "hex", "palette", "title", "uppercase", "viewport"].sort());
});
test("does not flag token classes or the stamp class", () => {
  assert.deepEqual(scan(`<span className="stamp bg-good-soft text-good rounded-control">`, "tsx"), []);
});
test("token blocks in css are exempt, other css hex is not", () => {
  assert.deepEqual(scan(`:root {\n  --c-app: #F5F6F8;\n}`, "css"), []);
  assert.equal(scan(`.x { color: #123456; }`, "css")[0].rule, "hex");
});
```

- [x] **Step 2: Run to verify failure** — `node --test scripts/style-gate.test.mjs` → FAIL, module not found.

- [x] **Step 3: Implement `style-gate.mjs`**

Rules: `hex` `/#[0-9a-fA-F]{6}\b/`; `gradient` `/gradient/i`; `palette` `/\b(?:bg|text|border|ring|from|via|to|fill|stroke|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}\b|\b(?:white|black)\/\d+/`; `arbitrary-size` `/\btext-\[\d/`; `arbitrary-radius` `/\brounded-\[/`; `pulse` `/animate-(?:pulse|ping)/`; `uppercase` `/\buppercase\b/`; `viewport` `/\b[hw]-screen\b/`; `title` `/\stitle=/` (tsx only). For `css`, only `hex` and `gradient` apply, and lines between a selector line starting with `:root` and its closing `}` are skipped.

- [x] **Step 4: Seed the allow-list** — run the CLI once, write every currently failing file path (one per line) into `style-gate-allow.txt`, then run `npm run gate` → exit 0.

- [x] **Step 5: Wire it** — `package.json`: `"gate": "node scripts/style-gate.mjs"`; `scripts/check.py` after the typecheck line: `_run("web style gate", [_npm(), "run", "gate"], cwd=WEB)`. Run `npm test` → PASS (the gate test runs with it).

- [x] **Step 6: Commit** — `git commit -m "chore(ui): style gate with an allow-list that must shrink to nothing"`

### Task 3: Flat brand mark, dead code out, old motion out

**Files:**
- Create: `app/web/src/components/brand.tsx`
- Modify: `app/web/public/favicon.svg`, `app/web/public/saba_logo.svg` (replace content), `app/web/src/components/ui.tsx:1838-2210` (delete the old `BrandMark`) and `Panel`'s `rise` prop (no caller passes it; `useArrivals` and the `.rise` class stay, because an arriving item is a change), `app/web/src/styles.css` (delete every `saba-*` keyframe and `.anim-*` class, `.phone`…`.phone-input` (unused since the console was rewritten), `.rise-1`…`.rise-4`; add `.motion-fast`/`.motion-base`/`.motion-slow`). The console's own classes (`.chat-*`, `.journey-*`, `.confetti-piece`, `.cheer`, `.code-dots`, `.typing-dot`, `.sticker-pop`, `.console-live`) stay until Task 14 rebuilds the console.
- Delete: `app/web/src/components/CyberCursor.tsx`, `app/web/src/components/motion.tsx`, `app/web/public/modal_preview.html`, `app/web/dist/modal_preview.html`
- Modify: `app/web/package.json` (remove `animejs`), `app/web/src/features/dashboard/DashboardPage.tsx:26` and its `AnimatedNumber` use (plain figure)

**Interfaces:**
- Produces: `BrandMark({ size?: number; className?: string })` — a static SVG robot head (helmet, visor, two eyes, antenna) drawn with `fill="currentColor"` and `fill="var(--c-surface)"` for the visor cut-out only; no `<defs>`, no gradient, no animation class. Used by the rail, the gate, the lock screen and the first-run screen.
- Produces: CSS utilities `.motion-fast`, `.motion-base`, `.motion-slow` (transition-duration + easing on `transform, opacity, background-color, border-color, color`).

- [x] **Step 1: Draw `BrandMark`** in `brand.tsx` on a 24×24 grid; export it; export the same paths as a string for the two public SVGs (write the SVG files by hand from the same path data, `fill="#2563EB"` for the favicon since a file cannot read a token — the only hex outside `styles.css`, allow-listed by name in the gate).

- [x] **Step 2: Replace imports** — every `import { BrandMark } from "./components/ui"` (and `../../components/ui`) becomes `from "../../components/brand"`. Delete the old component and the `useId`/`useRef` lines it alone used.

- [x] **Step 3: Delete the files and the keyframes** listed above; remove `animejs` with `npm uninstall animejs`; replace `AnimatedNumber` in the Dashboard with the plain formatted figure.

- [x] **Step 4: Verify** — `npm run typecheck && npm run build && npm test && npm run gate` → PASS (remove the deleted files' lines from the allow-list). `grep -rn "saba-\|anim-pupil\|anim-beam" src` → no hits. Start the demo, open `/dashboard` and `/inventory` in both themes: the rail and the Sell dialog header show the flat mark; nothing on the page moves on load; the run console still renders as before.

- [x] **Step 5: Commit** — `git commit -m "feat(ui): flat brand mark; remove the cursor engine, the mascot animation and anime.js"`

### Task 4: The shell — rail, top bar, status strip, reload prompt

**Files:**
- Create: `app/web/src/components/StatusStrip.tsx`, `app/web/src/components/statusStrip.ts`, `app/web/src/components/statusStrip.test.ts`
- Modify: `app/web/src/App.tsx` (`Shell`, `SystemBanner`, `Sidebar`, `NavRow`, `RailFoot`, `DesktopWindowControls`, the `beforeunload` effect at :299-309), `app/web/src/components/ui.tsx` (`PageHeader` :85-155, delete `Footer` :190-200), `app/web/src/components/notifications.tsx:281` (trigger → `IconButton`, the `ping-ring` unread dot → a static 8 px `bg-bad` dot), `app/web/src/features/onboarding/HelpMenu.tsx:49-61` (trigger → `IconButton`, label "Help"), `app/web/src/features/onboarding/HelpMenu.tsx:366-396` (welcome rows one line each, drop the paragraph), `app/web/src/styles.css` (`.rail-edge`, `.tab` → replaced by `.nav-active`; delete `.ping-ring`)
- Delete: `app/web/src/components/AppFooter.tsx`

**Interfaces:**
- Produces: `type StripHealth = { version: string; safe_mode: boolean; accounts: number; worker_running: boolean; alive?: number }` and `stripText(health: StripHealth | undefined, state: "loading" | "error" | "ok", port: number): { left: string; right: string; tone: "good" | "bad" | "muted" }` in `statusStrip.ts`. `left` is `online :<port> · worker running · safe mode on` (or `worker stopped`, `safe mode off`); on `error` it is `not answering` with `right` empty and tone `bad`; on `loading` it is `checking…` with tone `muted`. `right` is `<alive> alive / <accounts> accounts · v<version>`.
- Produces: `StatusStrip()` rendering `stripText` of the shared `["health"]` query merged with `account-stats.by_liveness.alive`, port from `location.port`; 24 px, `bg-sunken`, `text-xs font-mono text-muted`.
- Produces: `PageHeader` without `subtitle` (no page passes one today); the search icon button and help icon button in `global.trail` on every page; `lead` keeps Inventory's chip.
- Produces: `SystemBanner` copy, one line each: claim banner "Signed in with the vault key only. Create the owner account." · *Create your account*; worker banner "The worker is not running — nothing scheduled will happen." (or the stall reason); fake banner "Development instance — Telegram is simulated."

- [x] **Step 1: Write the failing test**

```ts
// app/web/src/components/statusStrip.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { stripText } from "./statusStrip.ts";

const health = { version: "0.1.0", safe_mode: true, accounts: 48, sellable: 26, worker_running: true } as never;
test("ok", () => {
  const t = stripText({ ...health, alive: 36 } as never, "ok", 8765);
  assert.equal(t.left, "online :8765 · worker running · safe mode on");
  assert.equal(t.right, "36 alive / 48 accounts · v0.1.0");
  assert.equal(t.tone, "good");
});
test("error says not answering and nothing else", () => {
  assert.deepEqual(stripText(undefined, "error", 8765), { left: "not answering", right: "", tone: "bad" });
});
test("loading says checking", () => {
  assert.equal(stripText(undefined, "loading", 8765).left, "checking…");
});
```

(`alive` comes from the `account-stats` query's `by_liveness.alive`; the signature takes it merged in by the caller.)

- [x] **Step 2: Run** — `npm test` → FAIL, module not found.
- [x] **Step 3: Implement `statusStrip.ts` and `StatusStrip.tsx`**; mount `StatusStrip` where `AppFooter` was; delete `AppFooter.tsx` and ui's `Footer`.
- [x] **Step 4: Restyle the rail** — `bg-rail border-r border-rail-line`; brand block 48 px with `BrandMark size={22}` and "TG Sell" `text-base font-semibold`; group labels `text-xs font-medium text-rail-muted` sentence case; items 34 px `rounded-control`; active = `bg-accent-soft text-accent` with a 2 px `bg-accent` bar on the left (`.nav-active::before`); badges `text-xs font-mono bg-rail-raised`; collapsed width 56; expanded 232; auto-collapse below 1280 (`useCramped` query becomes `(max-width: 1279px)`); off-canvas below 1024 (existing `md:` logic moves to `lg:`).
- [x] **Step 5: Restyle the top bar** — height 48, title `text-md font-semibold`; trail order: safe-mode shield · search `IconButton` (opens the palette, every page; the Dashboard's wide box goes) · help `IconButton` · bell `IconButton` · stop. Divider between page actions and trail stays.
- [x] **Step 6: `beforeunload` only in app mode** — register the handler only when `matchMedia("(display-mode: standalone)").matches || window.toolbar?.visible === false` (the Chromium `--app` window has no toolbar; a browser tab and the headless test browser do).
- [x] **Step 7: Welcome dialog** — five `WelcomeRow`s keep their titles; each body becomes its first sentence; the closing paragraph is removed; footer buttons stay.
- [x] **Step 8: Verify** — `npm run typecheck && npm run build && npm test` → PASS. Demo at 1440: rail light with accent pill; status strip reads `online :8766 · worker running · safe mode on` and `36 alive / 48 accounts · v0.1.0`; at 1024 the rail is icons; at 900 the rail is a drawer behind the menu button; a page reload in the headless browser shows **no** dialog.
- [x] **Step 9: Commit** — `git commit -m "feat(shell): neutral rail, icon-only top bar, honest status strip, no reload prompt in a browser"`

---

## Phase 1 — shared components

### Task 5: Button, IconButton, Panel `flush`, PageHeader

**Files:**
- Modify: `app/web/src/components/ui.tsx` (`BUTTON_VARIANTS` :1558-1572, `Button` :1576-1608, `IconButton` :1612-1664, `MenuItem` :2874-2935, `Panel` :215-320, `Grid` :323-341, `PageFill` :167-188)
- Modify: the 20 call sites of `variant="default"` → remove the prop; `variant="soft"` → `active`; `variant="subtle"` → `ghost`; the six files using `rounded-none border-0 shadow-none` / `border-x-0 border-t-0` on a `Panel` → `flush`

**Interfaces:**
- Produces: `Button` props `variant?: "primary" | "secondary" | "ghost" | "danger" | "link"` (default `secondary`), `size?: "sm" | "md" | "lg"` (28/32/36), `active?: boolean` (accent-soft fill, accent text), `loading?: boolean`, `title?: string` (tooltip); child SVGs sized `[&_svg]:size-4` (`sm`: `size-3.5`). `IconButton` sizes `sm` 28 / `md` 32, child SVG `size-4` (`sm` `size-3.5`). `MenuItem` child SVG `size-3.5`. `Panel` gains `flush?: boolean` (no radius, border or shadow; the hairline under the header stays) and `meta?: ReactNode` (a short fact — a count, an age — drawn inline after the title in `text-xs text-faint`); `hint` renders as the title's tooltip only; header height 36. `Grid` gap `gap-3`. `PageFill` non-flush padding `p-4`.

- [x] **Step 1: Change the vocabulary** per the interface; keep the `press` class; remove `shadow-xs`/`shadow-sm` from every variant. Every existing `hint` that is a count or an age (e.g. Getting started's "4 of 6 done", Revenue's "30 days · $9.65 received") moves to `meta` at its call site; sentences stay `hint`.
- [x] **Step 2: Update call sites** — `grep -rn 'variant="default"\|variant="soft"\|variant="subtle"' src` until empty; replace the six hand-written flush overrides with `flush`.
- [x] **Step 3: Verify** — typecheck, build, test → PASS. Demo: Inventory, Users, Activity, Settings panels sit flush with no corner gap; buttons are 32 px with no shadow.
- [x] **Step 4: Commit** — `git commit -m "refactor(ui): button vocabulary, flush panels, tooltip hints"`

### Task 6: Stat, Pill, Segmented, Tabs, Toggle, Callout, EmptyState

**Files:**
- Modify: `app/web/src/components/ui.tsx` (`Stat` :454-618, `Pill` :1015-1048, `Segmented` :2275-2409, `Tabs` :381-450, `Toggle` :2497-2566, `Callout` :678-728, `EmptyState` :1424-1454)

**Interfaces:**
- Produces: `Stat` caption `text-sm font-medium text-muted` sentence case, figure `text-2xl font-mono`, `active` = 2 px accent bar on the left edge. `Pill` tones lose the `ring-1` and `shadow-2xs` (flat tint only), child SVG `size-3`. `Segmented` root is `overflow-x-auto scroll-x` with `whitespace-nowrap` buttons (never wraps); the sliding pill stays. `Tabs` 36 px with a 2 px accent underline. `Toggle` `sm` 20×36, `md` 24×44, green/red kept. `Callout` default is one line (`py-2`, no `title` unless given). `EmptyState` = icon 40 px tile, title `text-base font-semibold`, one `text-sm` line, one action.

- [x] **Step 1: Apply the changes.** Remove `uppercase` and its tracking from `Stat`'s caption, `MenuLabel`, the table's group heading row and every other `ui.tsx`/`table.tsx` use; keep `.stamp` (CSS `text-transform`) on `Pill` only.
- [x] **Step 2: Verify** — typecheck/build/test → PASS. Demo `/inventory` at 768 px: the tab bar scrolls sideways; no label breaks across two lines. `/sales`: tiles read as sentence-case captions with mono figures.
- [x] **Step 3: Commit** — `git commit -m "refactor(ui): sentence-case tiles, non-wrapping segments, one-line callouts"`

### Task 7: `Stepper` and the shared formatters

**Files:**
- Create: `app/web/src/components/stepper.tsx`, `app/web/src/components/stepper.ts`, `app/web/src/components/stepper.test.ts`, `app/web/src/components/format.ts`, `app/web/src/components/format.test.ts`

**Interfaces:**
- Produces: `stepState(index: number, current: number): "done" | "active" | "todo"` in `stepper.ts`; `Stepper({ steps: { label: string }[]; current: number; size?: "sm" | "md" })` in `stepper.tsx` — a horizontal strip: 22 px circle (tick when done, number otherwise), label `text-sm`, hairline connectors, `aria-current="step"` on the active one.
- Produces: `bytes(n: number | null): string` (`—`, `512 B`, `1.5 KB`, `2.0 MB`) and `duration(seconds: number): string` (`45s`, `3 min`, `1.5 hours`, `2 days`; same rounding as `humanWindow`, which becomes a re-export) in `format.ts`.

- [x] **Step 1: Tests**

```ts
// stepper.test.ts
test("states", () => { assert.equal(stepState(0, 2), "done"); assert.equal(stepState(2, 2), "active"); assert.equal(stepState(3, 2), "todo"); });
// format.test.ts
test("bytes", () => { assert.equal(bytes(null), "—"); assert.equal(bytes(512), "512 B"); assert.equal(bytes(1536), "1.5 KB"); assert.equal(bytes(2_097_152), "2.0 MB"); });
test("duration", () => { assert.equal(duration(45), "45s"); assert.equal(duration(180), "3 min"); assert.equal(duration(5400), "1.5 hours"); assert.equal(duration(172800), "2 days"); });
```

- [x] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [x] **Step 5: Replace the duplicates** — `IncomingDeliveriesCard.tsx:25`, `ConversationDrawer.tsx:105`, `SiteSettings.tsx:665` → `bytes`; `SettingsPage.tsx:286`, `SiteSettings.tsx:810` → `duration`.
- [x] **Step 6: Verify** typecheck/build/test → PASS. **Step 7: Commit** — `git commit -m "feat(ui): shared Stepper and formatters"`

### Task 8: Modal, Drawer, overlay stack, DataTable chrome

**Files:**
- Create: `app/web/src/components/overlayStack.ts`, `app/web/src/components/overlayStack.test.ts`
- Modify: `app/web/src/components/ui.tsx` (`overlayStack` :2579, `useDismissable` :2581-2618, `useDismiss` :2974-3057, `Modal` :3059-3190, `Drawer` :3192-3268, `Dropdown` :2637-2826), `app/web/src/components/table.tsx` (toolbar :780-841, selection bar :1283-1302, `filterPanel` default :272, `hideBelow` :127-128/:159-189/:450-480, `useShownTiers`)
- Modify: the 24 `hideBelow` uses across pages (remove the prop)

**Interfaces:**
- Produces: `class OverlayStack { push(close: () => void): () => void; isTop(close): boolean; size: number; closeTop(): boolean }` in `overlayStack.ts`; `push` returns the unregister function. `ui.tsx` uses one shared instance; Escape calls `closeTop()` from a single `keydown` listener registered once on `window` (replacing the per-overlay listeners).
- Produces: `Modal` `width?: "sm" | "md" | "lg" | "xl" | "full"` = 480/640/800/960/96vw, header 48 px, body `p-4`, footer `bg-sunken`; `Drawer` `width?: "sm" | "md" | "lg"` = 480/640/800 (default `md`) and an optional `tabs?: { value: string; label: string; count?: number }[]` + `tab: string` + `onTab: (next: string) => void` that draws a sticky `Tabs` strip under the header. Call sites move: Modal `2xl`/`3xl` → `xl` (SellSelection ×2, RunConsole); Drawer `max-w-lg` → `sm` (ActivityPage), `max-w-xl` → `md` (ManualSell), `max-w-2xl` → `md` (UsersPage, BuyerPriceList). `DataTable` `filterPanel` defaults to `false`; rows 36 px (compact 32); the selection bar is `bg-raised border border-line rounded-float shadow-pop`; `hideBelow` and `useShownTiers` are deleted (columns never drop; the View menu keeps `defaultHidden`).

- [x] **Step 1: Test**

```ts
// overlayStack.test.ts
test("escape closes only the top layer", () => {
  const s = new OverlayStack(); const log: string[] = [];
  const a = s.push(() => log.push("modal")); const b = s.push(() => log.push("menu"));
  assert.equal(s.closeTop(), true); assert.deepEqual(log, ["menu"]);
  b(); // the menu unregisters itself after closing
  assert.equal(s.closeTop(), true); assert.deepEqual(log, ["menu", "modal"]); a();
  assert.equal(s.closeTop(), false);
});
test("a layer removed out of order does not break the top", () => {
  const s = new OverlayStack(); const a = s.push(() => {}); const b = s.push(() => {});
  a(); assert.equal(s.size, 1); assert.equal(s.isTop(b), true as never);
});
```

- [x] **Step 2: Run** → FAIL. **Step 3: Implement** the class and rewire `useDismissable`/`useDismiss` to it with the single window listener. **Step 4: Run** → PASS.
- [x] **Step 5: Modal/Drawer sizes and chrome**; `Drawer` tabs strip; delete `hideBelow` end to end; `filterPanel` default off; selection bar restyle.
- [x] **Step 6: Verify** — typecheck/build/test → PASS. Demo: open the Sell dialog, open its buyer select's parent menu, press Escape twice: first the menu closes, then the dialog. `/inventory` at 1024: all columns present, table scrolls sideways, pinned Number and Actions hold.
- [x] **Step 7: Commit** — `git commit -m "refactor(ui): one overlay stack, sized modals and drawers, tables that never drop columns"`

---

## Phase 2 — Inventory and selling

### Task 9: Inventory tabs, toolbar, banners, columns

**Files:**
- Create: `app/web/src/features/inventory/inventoryTabs.ts`, `app/web/src/features/inventory/inventoryTabs.test.ts`
- Modify: `app/web/src/features/inventory/InventoryPage.tsx` (`FATES`/`FATE_TABS` :118-143, `setStateFilter` :762-788, `quickTabs` :2128-2245, the banners :2379-2456, `baseColumns` Registered render :1393-1401, `HealthCell` :3575-3635, `filterPanel` :3072, the `SearchInput` width :2258)

**Interfaces:**
- Produces: `TAB_FROZEN_BANNED = "frozen_banned"`; `tabFromParams(params: URLSearchParams): string` (returns `ready`, `twofa_waiting`, `frozen_banned`, a fate, `quarantined`, an availability, `multi`, or `""`); `applyTab(params: URLSearchParams, value: string): URLSearchParams` (clears `availability`, `disposition`, `undispositioned`, `twofa_waiting`, `ready`, `page`, `sort`, `col.sort`, then sets the one axis; `frozen_banned` appends `disposition=frozen` and `disposition=banned`); `tabCountFor(value: string, stats: AccountStats): number | undefined` (`frozen_banned` = `dispo.frozen + dispo.banned`).

- [x] **Step 1: Tests**

```ts
test("frozen_banned sets both dispositions and clears the rest", () => {
  const p = applyTab(new URLSearchParams("availability=sellable&page=3&sort=-worth"), "frozen_banned");
  assert.deepEqual(p.getAll("disposition"), ["frozen", "banned"]); assert.equal(p.get("availability"), null); assert.equal(p.get("page"), null);
});
test("a lone frozen or banned bookmark still lands on the merged tab", () => {
  assert.equal(tabFromParams(new URLSearchParams("disposition=frozen")), "frozen_banned");
  assert.equal(tabFromParams(new URLSearchParams("disposition=banned")), "frozen_banned");
  assert.equal(tabFromParams(new URLSearchParams("disposition=frozen&disposition=banned")), "frozen_banned");
});
test("other axes are untouched", () => {
  assert.equal(tabFromParams(new URLSearchParams("ready=true")), "ready");
  assert.equal(tabFromParams(new URLSearchParams("disposition=dead")), "dead");
  assert.equal(tabFromParams(new URLSearchParams("availability=sold")), "sold");
  assert.equal(tabFromParams(new URLSearchParams("")), "");
});
test("count sums the two fates", () => {
  assert.equal(tabCountFor("frozen_banned", { by_disposition: { frozen: 1, banned: 2 }, by_availability: {} } as never), 3);
});
```

- [x] **Step 2: Run** → FAIL. **Step 3: Implement** `inventoryTabs.ts` and use it in the page (`quickTabs.value`, `onChange`, the option list: Active Stock · Unverified · 2FA Waiting · Held · Offered · Sold · Frozen & banned · Dead · Deleted · Duplicate · Set aside · All). The server already reads repeated `disposition` as an `IN` (`services/inventory.py:138`), so the merged tab is one request. **Step 4: Run** → PASS; on the demo `?disposition=frozen&disposition=banned` lists both seeded rows.
- [x] **Step 5: Header and toolbar** — the page title "Inventory" is drawn (not `sr-only`); search box 320 px beside it in `lead`; `filterPanel={false}`.
- [x] **Step 6: Banners** — each of the three becomes `Banner` with one sentence and one button: *2FA Waiting*: "N accounts can start the 7-day reset" · *Reset 2FA*; *Frozen & banned*: "Recheck the session before releasing" · *Recheck*; ready-for-nobody: "N ready, nothing connected to sell them" · *Connects*. The `HINT` paragraphs stay as toast bodies only.
- [x] **Step 7: Cells** — `OutcomeMark` returns null for `registered`; `HealthCell` draws the provider badge only when `provider` is `nodemaven` or `kookeey`, as a `Pill size="sm" tone="neutral"`; the `text-[9px]`/`purple-500`/`blue-500` classes go.
- [x] **Step 8: Verify** — gates PASS; demo: the tab bar reads as listed, the merged tab shows the frozen and the banned row, the stamp still says which; no `REGISTERED` stamp on rows; `npm run gate` with `InventoryPage.tsx` removed from the allow-list → PASS.
- [x] **Step 9: Commit** — `git commit -m "feat(inventory): one Frozen & banned tab, one-line banners, calmer rows"`

### Task 10: Inventory selection bar and row menu

**Files:**
- Modify: `app/web/src/features/inventory/InventoryPage.tsx` (`selectionActions` :2559-2835, `actions` :2836-3070)

**Interfaces:**
- Consumes: `tabFromParams` from Task 9.
- Produces: selection bar = count · note · Verify · Sell · [Reset 2FA (7 days) on `twofa_waiting`] · [Recheck session on `frozen_banned`] · More. More menu items in order: Try a fresh exit · Sign other devices out · Change proxy… · (divider) Clear all data · (divider) Hold back · Put back to sellable · the five `FATE_OPTIONS` · (divider, only when any) Sign out N sold accounts. Row menu items in order: Sign other devices out · Change proxy… · (divider) Clear all data · (divider) Hold back **or** Release · the five fates (sellable rows only) · (divider, only when unfinished) Sign out.

- [x] **Step 1: Apply** — remove *Trigger 7-Day 2FA Reset* and *Recheck frozen session* from More; remove *Get the login code*, the *Sell it* label, *Sign out (record the sale)* and the *Finish the sale* label from the row menu; remove the `MenuLabel` headings except *N accounts* on the bar; shorten every `title` on these items to one line.
- [x] **Step 2: Verify** — gates PASS; demo: tick three rows, the bar shows four controls; on the 2FA Waiting tab a fifth; the row menu shows at most nine items.
- [x] **Step 3: Commit** — `git commit -m "feat(inventory): one home per action on the bar and the row menu"`

### Task 11: Account drawer

**Files:**
- Modify: `app/web/src/features/inventory/AccountDrawer.tsx` (view-mode toggle :124-127/:328-399, the three banners :407-487, `NoteSection` :1172-1317, `Section` :1393-1419)
- Modify: `app/web/src/features/inventory/AccountActions.tsx` (`ExitRow` provider badge :264-277, `ActionRow` titles)

**Interfaces:**
- Consumes: `Drawer` `tabs` from Task 8; `Pill`, `Callout` from Task 6.
- Produces: drawer `width="md"`, `tabs` Overview · Session · Chats · Activity · Note (counts on Chats and Activity); the tab is `useState` inside the drawer (not the URL); each tab renders only its sections; a single `StatusLine` under the readiness pill replaces the three banners: *2FA reset running · completes 11 Nov 14:50* with *Cancel*, *Frozen · recheck before releasing* with *Recheck*, *Saved at the password wall · cannot reset* with no button.

- [x] **Step 1: Apply** — delete `viewMode`, the toggle button, the "Continuous scroll" strip and the `section-*` ids; render per tab; collapse the banners into `StatusLine`; `NoteSection` becomes title *Note*, the text as written in a `textareaClass` read-only box with Edit and Copy icon buttons, no line classification, no "Permanent account log" footer; `Section` headings sentence case `text-sm font-medium text-muted`.
- [x] **Step 2: Verify** — gates PASS; `AccountDrawer.tsx`, `AccountActions.tsx` off the allow-list; demo: open a sellable row → Overview; a 2FA Waiting row → one status line with Cancel; the drawer's header says the number once.
- [x] **Step 3: Commit** — `git commit -m "feat(inventory): the account drawer says each thing once, on one tab strip"`

### Task 12: Hand-sale drawer copy

**Files:**
- Modify: `app/web/src/features/inventory/ManualSell.tsx` (`DealStrip` hint :676, `CodeStep` :1083-1090, the price hint :534-549, the sign-out label :581-592, `FateSection` :1407-1410 and :1425-1430, `whyDisabled` sentences)

- [x] **Step 1: Apply** the one-line versions: buyer hint removed; step 2 idle text "Telegram sends the code once the buyer starts signing in"; price hint `Listed $0.40 · 8 m ago`; sign-out line "Sign this account out · required by TG-LioN | API" or "· optional"; fate summary line "Didn't sell? Record what happened" with no second line; inside, the sold sentence goes.
- [x] **Step 2: Verify** — gates PASS; demo: open Sell by hand on a ready row; every text block is one line; the footer reason still shows when the price is empty.
- [x] **Step 3: Commit** — `git commit -m "feat(inventory): hand-sale drawer in one-line copy"`

### Task 13: Sell dialog

**Files:**
- Modify: `app/web/src/features/inventory/SellSelection.tsx` (delete `MobilePhoneSimulator` :71-332, the waiting screen :673-750, the minimised pill :752-783; rebuild the modal body :785-1245)

**Interfaces:**
- Consumes: `Modal width="md"`, `Toggle`, `Callout`, `Stat` from Phase 1.
- Produces: `SellSelectionModal` props unchanged. Body top to bottom: `Field "Buyer"` select · `Field "Through"` select (only when `data.sellers.length > 1`) · a four-cell strip (Accounts · Worth · Countries as flag chips · Skipped) · the skipped list with *Keep sellable only (N)* · `Toggle` "Sign out at the end of the batch" · the re-offer `Checkbox` when recoverable · blockers as one `Callout tone="bad"` (first line) · the arming checkbox with label "Sell N accounts to {buyer} · each is signed out on the buyer's receipt" · footer Cancel · *Start selling N*. While `waitingForRun`, the same modal shows a one-line `Callout` "Starting… the console opens when the worker picks it up" with *Run in background*. Minimise/fullscreen controls are not offered on this dialog.

- [x] **Step 1: Rebuild** the body as above; delete the three removed blocks, the `saba_logo.svg` icon (use `Icon.Sell`), and the other-runs UI — the active-runs alert, the footer *Stop Run #N* buttons, `liveRunsList`, `activeRunsQuery`, `emergencyStop`, `haltRunId` and its `ConfirmDialog` (stopping a run lives on its console and on the runs board); keep every other mutation and effect (`preview`, `start`, `pollRuns`, `taskQuery`, the 25 s timeout, `namedSet`).
- [x] **Step 2: Verify** — gates PASS; `SellSelection.tsx` off the allow-list; demo: tick three ready rows → Sell: one column, the tick arms *Start selling 2* after *Keep sellable only*; Space ticks, Enter starts (the fake Telegram runs it) and the console opens on that run.
- [x] **Step 3: Commit** — `git commit -m "feat(selling): one-column Sell dialog, no preview theatre"`

### Task 14: Run console and runs board

**Files:**
- Create: `app/web/src/features/inventory/chat.test.ts`
- Modify: `app/web/src/features/inventory/RunConsole.tsx` (delete `Journey` :642-749, `Phone` :1031-1213, `StatusBar`, `Confetti`, `Tally` chips' glow, the internal minimised pill :386-417; rebuild the modal body), `app/web/src/features/inventory/RunsPage.tsx` (`3xl:` :355, past-tile Stop :273-290), `app/web/src/features/inventory/chat.ts` (no behaviour change; the test pins it), `app/web/src/styles.css` (delete `.chat-*`, `.journey-*`, `.confetti-piece`, `.cheer`, `.code-dots`, `.typing-dot`, `.sticker-pop`, `.console-live` and their keyframes)

**Interfaces:**
- Consumes: `Modal width="lg"` with `onMinimize`/`onFullscreen` (the console keeps both).
- Produces: console header = title `Selling to {buyer}`, subtitle `{booked} sold · {money} · via {account}`; `head` = `Progress` + `done / total`; body = `grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]`: left `AccountList` (rows 36 px: flag · masked number · stage word · verdict `Pill`), right `Conversation` (`sunken` panel, bubbles `rounded-float`, ours `bg-accent-soft text-ink` right-aligned, theirs `bg-surface border border-line` left with a 2 px left border in the line's tone, notes centred `text-xs text-muted`, the code masked as `● ● ● ● ●`, the buyer's full line on hover, a typing row with three static dots while `WAITING`); bubbles render `line.text` and never `line.emoji` (the field stays in `chat.ts` for its tests); `Facts` as four `Row`s under the list; footer unchanged in function (Start another · Close · Stop after this account · Emergency stop) with `Button` variants secondary/secondary/secondary/danger.

- [x] **Step 1: Test `chat.ts` as it is**

```ts
test("a buyer line with emoji and angle brackets stays text and keeps the original", () => {
  const line = readMessage({ at: "2026-11-04T00:00:00Z", direction: "in", text: "<b>🎉 Congrats +48501234501 Add 0.65$</b>" } as never, "48501…501");
  assert.equal(line.side, "in"); assert.match(line.original ?? "", /Congrats/); assert.doesNotMatch(line.text, /<b>/);
});
test("a 200-line body reads short", () => {
  const long = Array.from({ length: 200 }, (_, i) => `line ${i}`).join("\n");
  const line = readMessage({ at: "2026-11-04T00:00:00Z", direction: "in", text: long } as never, "x");
  assert.ok(line.text.length < 160);
});
```

(Adjust the field names to `chat.ts`'s `TimelineEntry` shape when writing; the assertions are the contract.)

- [x] **Step 2: Run** → PASS or FAIL; if FAIL, fix `readMessage` so the assertions hold (strip tags by rendering as text, cap the short form).
- [x] **Step 3: Rebuild the console** per the interface; remove every `#00e5ff`/`#1de9b6`/`#c860ff`, `white/`, `shadow-[…]`, `animate-pulse`; the `Tally` becomes plain `Pill`s.
- [x] **Step 4: Runs board** — remove `3xl:` and the unreachable Stop on past tiles; cards use `Panel`.
- [x] **Step 5: Verify** — gates PASS; both files off the allow-list; demo: start a run from the Sell dialog, the console shows real bubbles as the fake buyer answers, the verdict stamps land, nothing glows; `/runs` lists it.
- [x] **Step 6: Commit** — `git commit -m "feat(selling): a plain conversation console and a calmer runs board"`

### Task 15: Change proxy, clear-all, unreachable review

**Files:**
- Modify: `app/web/src/features/inventory/AccountActions.tsx` (`ChangeExitDialog` prose :526-531/:619-624/:787-792/:839-842, `ClearAllDialog` :942-955), `app/web/src/features/inventory/UnreachableReview.tsx` (subtitle :113, table :140 → `DataTable`, error state)

- [x] **Step 1: Apply** one-line versions: "All N would share one address" (warn), "host:port or host:port:user:pass" (hint), provider picker note "Each gets its own exit in its own country, tested first"; clear-all keeps the six-item list and ends with "Irreversible at Telegram. Not a sign-out."; the review dialog uses `DataTable` with columns Number · Country · Attempts · Last try · Since, and an `ErrorState` with Retry.
- [x] **Step 2: Verify** — gates PASS; `UnreachableReview.tsx` off the allow-list; demo: Change proxy from a row and from the bar read the same.
- [x] **Step 3: Commit** — `git commit -m "feat(inventory): shorter proxy and clear dialogs; the unreachable review on the shared table"`

---

## Phase 3 — Dashboard, Prices, Sales, Buyers

### Task 16: Dashboard

**Files:**
- Modify: `app/web/src/features/dashboard/DashboardPage.tsx` (order of bands :223-470, remove the two panel buttons :387/:411, `AVAILABILITY_COLOR` :68-76 → `AVAILABILITY_TONE`, tile `hint`s, tile-band error), `app/web/src/features/onboarding/GettingStarted.tsx` (one line per step :56-104, footer :147), `app/web/src/components/charts.tsx` (`Donut` legend `<li onClick>` :593-597 → button; empty copy for `AreaLine`/`Sparkline`/`Donut`)

- [x] **Step 1: Apply** — band order: What is in the way · tiles · charts · ranking; tile `hint`s "Opens Inventory filtered to sellable" etc.; an `ErrorState` when `dashboard`/`stats` fail; `GettingStarted` rows = number/tick · title · status · button, no `what` paragraphs; chart empties read "No sales in this window".
- [x] **Step 2: Verify** — gates PASS; `DashboardPage.tsx`, `GettingStarted.tsx`, `charts.tsx` off the allow-list; demo at 1440 and 1024, both themes.
- [x] **Step 3: Commit** — `git commit -m "feat(dashboard): what is in the way first, one line per step"`

### Task 17: Prices

**Files:**
- Modify: `app/web/src/features/prices/PricesPage.tsx` (header tools :375-399 → chips only, `Refresh all`, matrix hint → tooltip :437, footer :514, paste modal title :553 and subtitle :554, the `LiveDot` :377 stays and Pulse's goes, matrix `min-h-[400px]` only from `lg`), `app/web/src/features/prices/PricePulse.tsx` (`LiveDot` :249 removed, layout :223-226 stays side by side from `xl` (1280) with each panel 280 px, below `lg` the panels lose the fixed height and grow, chips+select → one `select`, `ago()` → `RelativeTime`), `app/web/src/features/prices/BuyerPriceList.tsx` (footer :324-328 one line, `Flag` import from `ui`, warn text :184-201 one line), `app/web/src/components/PriceChart.tsx` (hex fallbacks :67-112/:299-300 → token fallbacks `var(--c-faint)` etc., tooltip → charts `Tip`)

- [x] **Step 1: Apply.** `BuyerChip` uses `IconButton size="sm"` for its two icons. The paste modal title: `Paste the price list for ${display_name}`.
- [x] **Step 2: Verify** — gates PASS; the four files off the allow-list; demo at 1440 the pair sits side by side; at 1024 stacked; one live dot.
- [x] **Step 3: Commit** — `git commit -m "feat(prices): one live dot, chips without a sentence, the pair side by side from 1280"`

### Task 18: Sales

**Files:**
- Modify: `app/web/src/features/sales/SalesPage.tsx` (remove the "Show which sales" `Segmented` :701-726 and the `unstated` leftovers :116/:239/:1016, `filterPanel={false}`, `ReconcileModal` icon :1193 → `Icon.ListChecks`, hints one line :1192/:1231/:1252/:1280, column titles :461/:574/:594 one line), `app/web/src/features/sales/tiles.tsx` (restyle on `Stat`)

- [x] **Step 1: Apply.** Tiles are the only slice control; `show` type loses `"unstated"`. Chart panels 220 px from `lg`, natural height below; the table panel 620 px from `lg`, `min-h-[480px]` below.
- [x] **Step 2: Verify** — gates PASS; both files off the allow-list; demo: pressing *Waiting* filters the table, pressing it again clears; the reconcile modal's icon matches its trigger.
- [x] **Step 3: Commit** — `git commit -m "feat(sales): the tiles are the filter"`

### Task 19: Buyers

**Files:**
- Modify: `app/web/src/features/buyers/BuyersPage.tsx` (delete the tile band :192-216, `BuyerCard` :390-570 rebuilt, `LiveRunsSwitch`/`SettlementSwitch` :1747-1865 → `Toggle` + existing `ConfirmDialog`, `AddBuyerModal` steps → `Stepper`, template `<div onClick>` :799 → `<button>`, verification-window buttons :898-934 → `Segmented`, `BuyerDetailsDrawer` :1290 → `Drawer width="md"`, trash → `IconButton tone="danger"`, the undefined classes :412/:516/:522/:528/:806/:1195/:1197/:1754/:1834, `3xl:` :249, `py-0.2` :812, avatar `hsl()` :2024-2025 → initials on `accent-soft`, every prose block in §C of the audit → one line, Title-Case toasts → sentence case)

**Interfaces:**
- Consumes: `Toggle`, `Stepper`, `Segmented`, `Drawer`, `IconButton`.
- Produces: `BuyerCard` = `Panel` with header (name · handle + copy · `Pill` active/paused as a button) · one row of four figures (`text-lg font-mono`) · one `text-sm text-muted` facts line `bot chat · 18 h window · sign-out required · balance $2.30` · footer: `IconButton`s Configure · Markers · Details · Health, then `Toggle sm` "Live runs" and `Toggle sm` "Auto-settle" with labels, then the trash.

- [x] **Step 1: Apply** the list above. Health opens from the connection `Pill` only when the card has no Health icon; keep one door: the footer icon.
- [x] **Step 2: Verify** — gates PASS; `BuyersPage.tsx` off the allow-list; demo: four cards two-up at 1440, one-up at 1024, no clipped footer; the live-runs toggle still raises its confirm.
- [x] **Step 3: Commit** — `git commit -m "feat(buyers): cards without the count row, switches as toggles, one door per act"`

---

## Phase 4 — Imports, Connects, Proxy

### Task 20: Imports

**Files:**
- Modify: `app/web/src/features/imports/ImportsPage.tsx` (drop the single-tab `Tabs` :155-167, `PageFill flush` without re-added padding :85, View menu into the History panel header), `ImportWizard.tsx` (`StepRail` :74-134 → `Stepper`; Source step fields' hints → placeholders :223-265; drop zone one line :274-317; `AfterStep` footer keeps *Full report* · *Import another folder* only :725-747; callouts :453-537/:574-589/:658-707 one line each), `PreviewReview.tsx` (`GroupChip` :386-423 → `Segmented`, `WhatHappensNext` :369-382 → `Stepper size="sm"`, callouts :140-204 one line, raw table :252 → `DataTable`, provider badge :59-63 → `Pill`), `HealthScan.tsx` (error state when `scan` fails :24/:93-97; callouts :137-203 one line), `ImportHistory.tsx` (tooltip :226 one line), `ImportReportModal.tsx` (`width="lg"`, raw table :332 → `DataTable`, inline raw button :288-297 → link, paragraphs :204-214/:281-299 one line), `IncomingDeliveriesCard.tsx` (tokens only, `ConfirmDialog` body one line, loading/error states), `vocabulary.tsx` (delete `REASON_LABEL`, `REASON_TONE`, `QuarantineGroup`, `groupQuarantine` :159-234; `Tile` → `Stat`), `Exits.tsx` (`text-[10px]` :90, palette :92-94 → `Pill`)

- [x] **Step 1: Apply.** *Open these accounts* appears once (the health scan's link); the footer keeps *Full report*.
- [x] **Step 2: Verify** — gates PASS; the nine files off the allow-list; demo: pre-scan `data.demo/pairs` → Review → Import → After, each step on the shared stepper; the report opens from History.
- [x] **Step 3: Commit** — `git commit -m "feat(imports): one stepper, one-line verdicts, shared tables"`

### Task 21: Connects — account cards and the connect modal

**Files:**
- Modify: `app/web/src/features/profile/ProfilePage.tsx` (`AccountCard` :390-820 rebuilt; duplicates :587/:660/:672 removed; `Figure` → shared; `hsl()` :822 → initials on `accent-soft`; `bg-surface/80 backdrop-blur` :225 → `bg-surface`), `ConnectAccount.tsx` (`Steps` :535-582 → `Stepper`; intro bullets :262-279 one line; hand-rolled segmented :985-1000 → `Segmented`; progress bar :479-484 → `Progress`; closing paragraph :1178-1184 one line; icons get `{...ICON}`)

**Interfaces:**
- Produces: `AccountCard` = `Panel`: header (avatar 36 · label · state `Pill` · handle · number · id · balance figure right) · four counts on one row · buyers reached as `Pill`s · one line `checked 3 m ago · next in 12 m` · footer `IconButton`s Open · Sync (or Reconnect) · Buyers · Scan, then Delete and More (More: rename/role, pause, import history, copy phone, copy id, disconnect, delete).

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; both files off the allow-list; demo: two cards two-up at 1440, one-up at 1024; the connect modal walks Number → Code → Sync → Done on the stepper (fake Telegram accepts any code).
- [x] **Step 3: Commit** — `git commit -m "feat(connects): account cards with one door per act; connect on the shared stepper"`

### Task 22: Account detail page

**Files:**
- Modify: `app/web/src/features/profile/AccountDetailPage.tsx` (hero :278-509 → `PageHeader` with a back `Button variant="link"` in `lead` and the actions Sync · Reconnect · More; hand-rolled tabs :512-563 → `Tabs`; `ChatBreakdown` strip removed; the overview `BuyersPanel` keeps one *Chat* per row and loses *Buyer history* and *Update record* (the tab and its own button do that); raw selects :1650/:1663 → `selectClass`; raw tables :1251/:1698/:1890 → `DataTable`; `inferCountry` :94-109 deleted (the API's `country_iso` or none); gradient avatars :112-120/:1005/:1317 → initials; `emerald`/`rose`/`amber` dots → tone tokens; `text-3xs` :869; `text-[#3b82f6]` :1342; `HistoryTab` and `SyncHistoryPanel` gain loading and error states)

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; file off the allow-list; demo: `/profile/8801712345678` and its four tabs; Back returns to Connects.
- [x] **Step 3: Commit** — `git commit -m "feat(connects): the account page on the shared header, tabs and tables"`

### Task 23: Conversation drawer on tokens

**Files:**
- Modify: `app/web/src/features/profile/ConversationDrawer.tsx` (wrap in `Drawer width="lg"`; delete the call buttons :403-423, mic :812-826, emoji and sticker sheets :881-941, bot quick commands :718, the attach sheet :848-875, `TG_AVATAR_GRADIENTS` :48-56 and sender colour hex :59-67; bubbles on `sunken`/`surface`/`accent-soft`; keep search, refresh, More (Follow · Export .txt · Export .json · Save visible), reply, file attach via one `IconButton`, send)

- [x] **Step 1: Apply.** Sender colour = `text-accent` for ours, `text-ink` for theirs. The day separators `text-xs text-muted`.
- [x] **Step 2: Verify** — gates PASS; file off the allow-list; demo: open a chat from the Conversations tab in both themes; the drawer follows the theme.
- [x] **Step 3: Commit** — `git commit -m "feat(connects): the chat drawer on the app's own tokens"`

### Task 24: Proxy tab, provider cards, exits table placement

**Files:**
- Create: `app/web/src/features/profile/ProviderCard.tsx`
- Modify: `app/web/src/features/profile/Proxies.tsx` (`MultiProviderSection` :255-641 → two `ProviderCard`s; delete `ProxyDiagnosticsSection` :1430-1800, `WorkflowGuide` :1802-1866, the "default route" `localStorage` flag :227-242, `ProxySummary` :68; render `ExitsPanel` under the cards; `ExitsPanel` filter chips :1364-1405 → `Segmented`, raw selects/search → `selectClass`/`SearchInput`, auto-refresh raw button → `Toggle sm`, `ring-warn-line`/`text-warn-ink`/`py-0.2`; one *Check exits*), `ProxyModals.tsx` (`StepStrip` :53-89 → `Stepper`; vendor switcher :363-390 → `Segmented`; `PM:122` headline uses the vendor's name; `PM:675-676` sentence removed; `border-primary` → `accent`), `app/web/src/features/activity/ActivityPage.tsx` (remove the Proxy Exits tab :483-498 and the Audit Reports tab :487-498)
- Delete: `app/web/src/features/activity/AuditReportsTab.tsx`

**Interfaces:**
- Produces: `ProviderCard({ vendor: "kookeey" | "nodemaven"; provider: <the per-vendor object the `proxy-provider` query already returns>; tourId?: string; onConnect: () => void; onEdit: () => void; onCheck: () => void; onDisconnect: () => void })` = `Panel`: header (vendor name · state `Pill` · gateway mono · balance figure only when the API returns one) · four figures (in pool · answering · failing · untested) · footer `Button`s Connect/Edit · Check exits · Disconnect (`ghost text-bad`), `flex-wrap`; loading skeleton and `ErrorState` from the query's state. Disconnect is the one dialog; the duplicate *Delete from vault* goes (same mutation). The first card carries `data-tour="proxy-account"` (the tour's missing anchor).

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; the four files off the allow-list; demo: `/profile?tab=proxy` shows two cards and the exits table; `/activity` has one tab; `/settings?tab=exits` lands on the Proxy tab.
- [x] **Step 3: Commit** — `git commit -m "feat(connects): one provider card, the exits table where its links point, no marketing tiles"`

---

## Phase 5 — TG Lab, Users, Audits, Settings, Account, Gate

### Task 25: TG Lab

**Files:**
- Modify: `app/web/src/features/tglab/TgLabPage.tsx` (stage :802-806 → `lg:flex-row` with the left list `max-h-[40vh]` below `lg`; raw search :815-823 → `SearchInput`; chips :840 → `Segmented`; badges :192-230 → `Pill`; copy handlers :722-754 → `CopyButton`; Open once per client panel (delete :1404/:1432 cards' second Open text and :1549/:1882 duplicates, keep the card's primary Open and the panel's *Open through exit*); copy number/code/2FA once each (:1634/:1673/:1706-1739 removed); status paragraphs :956-963/:1383-1387/:1540-1545/:1921-1924 one line; all palette and hex :142-1920 → tokens; gradient :1534 removed; raw buttons → `Button`; 13 native `title`s → `Tooltip`; accounts list error state)

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; file off the allow-list; demo at 1440 and 900 (stacked, list capped); select an account, the card shows one copy control per fact.
- [x] **Step 3: Commit** — `git commit -m "feat(tglab): one Open, one copy, tokens only, usable below 1024"`

### Task 26: Users and Audits

**Files:**
- Modify: `app/web/src/features/people/UsersPage.tsx` (`Panel flush`; toolbar `border-border/70` → `border-line`; `rounded-[7px]`; drawer error state :386; footnote :838-841 one line; Standing paragraph :487-491 one line), `app/web/src/features/activity/ActivityPage.tsx` (toolbar entity select :412 removed; `Panel flush`; `rounded-[6px]`; drawer footnote one line; `PageHeader` title "Audits & Logs")

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; both off the allow-list; demo both pages, both themes.
- [x] **Step 3: Commit** — `git commit -m "feat(users,audits): shared chrome, one line of copy"`

### Task 27: Settings

**Files:**
- Modify: `app/web/src/features/settings/SiteSettings.tsx` (`SettingSwitch`/`SettingNumber` rows → name · control on one 40 px row; description and env name into a `Tooltip` on the name; section paragraphs :580-585/:612-617/:652-658/:748-754/:794-801/:876-888 removed; `SectionTitle` `text-lg`; Diagnostics and Backup queries gain error states), `Lanes.tsx` (raw table :92 → `DataTable`; `text-warn-ink` :167/:200 → `text-warn`; the second panel's paragraph → one line under the table), `ApiKeys.tsx` (raw table :316 → `DataTable` with `IconButton`s; the keys panel header carries one *Copy upload link* and one *API reference* link to `/api/docs`; tunnel panel → one row: state `Pill` · address with copy · one `Button`; delete the guide panel :851-1013, the Python template :59-139 and the `Download Importer Script` action; `MintedDialog` keeps one *Copy link* and one *Copy key*; two hand-rolled switches → `Segmented`; tokens only), `SettingsPage.tsx` (`Panel flush`)

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; the four files off the allow-list; demo: Site Settings is a list of one-line rows; hovering a name shows its description; Lanes' note is readable in light theme.
- [x] **Step 3: Commit** — `git commit -m "feat(settings): one line per setting, the guide gone, lanes readable"`

### Task 28: Account, gate, lock, first run

**Files:**
- Modify: `app/web/src/features/account/AccountPage.tsx` (identity band on `surface`; `Tabs`; delete the Profile tab's "Device access" summary panel :453-468; EmptySeat :293-298 one line; `text-[11px]` :460; `tracking-[…]`), `TwoFactor.tsx` (`rounded-[…]`, `bg-white` :236 → `bg-surface` with `border-line`; one state word :100/:125; copy via `CopyButton`), `DevicePermissionsTab.tsx` (`section.panel` → `Panel`; raw checkbox :214 → `Toggle`; `window.confirm` :144/:155 → `ConfirmDialog`; `var(--accent)` :220 removed; prose :145/:156/:185/:202-203/:236-237/:304-307/:364-367 one line), `Gate.tsx` (`GateFrame` card `rounded-float` 480 px; `StepPills` → `Stepper`; "Secure Local Node" pill :171-180 removed; `GateError`/`Settled` → `Callout`; leads one line; the setup PIN input → `PinInput` from `ScreenLock.tsx`), `ScreenLock.tsx` (`sm:text-6xl` → `text-5xl`; `rounded-*`; the inline unlock promise :317-330 → the mutation; card paragraphs :566-575 one line), `app/web/src/features/setup/FirstRunPermissionsScreen.tsx` (`Toggle`, `Button`, `useToast`; delete the hand toast :140-145, `accent-blue`, `emerald`/`amber`, the unused `selected` set and the `localStorage` key)

- [x] **Step 1: Apply.** **Step 2: Verify** — gates PASS; the six files off the allow-list; demo: `/account` and its tabs; sign out from the person menu to see the gate (the demo re-mints a session on reload, so the gate is viewed once before reload), both themes.
- [x] **Step 3: Commit** — `git commit -m "feat(account,gate): shared chrome at the door and on the account page"`

---

## Phase 6 — responsive, copy, gate closed, docs

### Task 29: Three widths, copy pass, allow-list empty, docs

**Files:**
- Modify: `app/web/scripts/style-gate-allow.txt` (empty, keep the file with a comment line that the script ignores), `docs/UI-UX.md` (§10 *The look* rewritten for the neutral system; §2 navigation sketch updated; §4.2 Inventory tabs updated; a dated note at the top of §4.3, §4.6, §4.8b for what moved), `README.md` ("On screen" paragraph), `app/web/src/features/onboarding/tourSteps.tsx` (the `proxy-account` stop targets `data-tour="proxy-account"` on the first `ProviderCard`; bodies one line each), `app/web/src/features/onboarding/HelpMenu.tsx` (`HowItWorks` steps one line each)

- [x] **Step 1: Width pass** — on the demo, screenshot every route (`/dashboard /inventory /inventory?availability=sold /runs /prices /sales /buyers /imports /profile /profile?tab=proxy /profile/8801712345678 /tglab /users /settings /settings?tab=lanes /settings?tab=keys /activity /account`) at 1024×768, 1440×900 and 1920×1080 in both themes into `.playwright-mcp/final/`. Fix anything that overflows, wraps mid-word or stacks wrongly per spec §6.
- [x] **Step 2: Copy pass** — `grep -rn "\. [A-Z]" src/features src/components --include=*.tsx | grep -v "^.*//" | wc -l` as a rough count of two-sentence strings; open each hit and cut to one line or move to a tooltip.
- [x] **Step 3: Gate closed** — empty the allow-list; `npm run gate` → exit 0; make the gate's "stale entry" check irrelevant by the empty file.
- [x] **Step 4: Tour** — walk the eleven stops on the demo; every stop lands on a drawn anchor.
- [x] **Step 5: Docs** — rewrite `UI-UX.md §10` (tokens, radii, motion, the rail, the stamp as the one upper case); update the sketches and the Inventory tab list; README's screen list.
- [x] **Step 6: Full gate** — `python scripts/check.py` → every step green.
- [x] **Step 7: Commit** — `git commit -m "feat(ui): responsive pass, one-line copy everywhere, style gate closed, docs"`

---

## Phase 7 (optional) — virtualised tables

### Task 30: Virtualised Inventory and Sales rows

*Not built — optional, and it adds a runtime dependency.*

**Files:**
- Modify: `app/web/src/components/table.tsx` (`tbody` rows through a windowing hook when `rows.length > 120`), `app/web/package.json` (`@tanstack/react-virtual` — the one dependency this plan adds, and only in this optional task)

- [ ] **Step 1: Apply** windowing with a 36/32 px fixed row estimate; pinned columns keep `position: sticky` inside the scroller; the totals row stays sticky bottom.
- [ ] **Step 2: Verify** — `/inventory?size=2000` on a seeded 2,000-row demo (seed script extended by `COUNTRIES × 40` when run with `--big`) scrolls at 60 fps in the Chromium app window; gates PASS.
- [ ] **Step 3: Commit** — `git commit -m "perf(table): windowed rows past 120"`
