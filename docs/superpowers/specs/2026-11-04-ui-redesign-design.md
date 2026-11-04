# UI redesign — every screen, one system (2026-11-04)

Frontend only. Nothing in `app/server` changes. Every API contract, confirm token, safety gate and
audit line stays exactly as it is; what changes is what the operator sees and how many clicks it
takes. Decided with the operator on 2026-11-04 after a full read of the docs, the ledgers, the
code and 44 screenshots of the demo instance (`.playwright-mcp/audit/`, gitignored).

Decisions the operator made for this spec:

| Question | Decision |
|---|---|
| Visual direction | **Clean neutral**: near-white surfaces, cool grey lines, graphite ink, one blue accent; dark theme derived from the same neutral |
| Brand mark | **Flat robot**: the mascot as a single-colour flat icon, no gradient, glow or animation |
| Selling screens | **Clean console**: no scripted preview in the Sell dialog; the live console is a plain chat panel beside the account list |
| Stat-tile rows | **Dashboard and Sales only**; Buyers' count row and the Connects detail strip go |
| Inventory tabs | **Banned and Frozen are one tab** |
| Colour | **No gradients anywhere** |

---

## 1. Goals, non-goals, principles

**Goals.** One design under two themes. Every page modern, clean, dense enough for a 500-row
table, usable at 1024 px and fluent at 1440 and 1920. No duplicated control, no instructional
paragraph, no decoration that is not information. Workflows rebuilt so the common path is the
shortest path: import → prove → sell → settle → read the money.

**Non-goals.** No backend change. No new UI framework or component library. No new charting
library. No i18n, no mobile app, no bulk destructive action beyond what exists. Virtualising the
Inventory table is a separate phase at the end, not a precondition.

**Principles, in priority order.**
1. *One fact, one home.* A thing is shown once and acted on from one door.
2. *Density over decoration.* 36 px rows, tabular figures, one accent, colour only for meaning.
3. *Words are controls or facts.* One line per control. Explanations go on hover, never on the
   page. Sentence case. No internal names (`live_runs_enabled`, `B29`, MTProto) in the UI.
4. *Flat.* Every fill is an opaque token. Alpha only on scrims and shadows. No gradient, no glow.
5. *Motion reports a change.* Nothing moves because a page opened. Toggles, drawers, menus and
   the segment pill move; data does not bounce.
6. *Honest.* No mock preview, no invented metric, no lamp without a fact behind it.

---

## 2. Design tokens (`app/web/src/styles.css`)

Semantic names stay (`--c-*` → `--color-*`) so the 83 files keep compiling; the **values** change,
missing tokens are added, and three utilities get names. Primitives are not exposed to pages.

### 2.1 Colour — light

| Token | Value | Role |
|---|---|---|
| `app` | `#F5F6F8` | window canvas behind panels |
| `surface` | `#FFFFFF` | panels, table rows, header bands |
| `raised` | `#FFFFFF` | menus, popovers, drawers, modals |
| `sunken` | `#F0F2F5` | table head, footers, inset boxes, inputs' resting background |
| `line` | `#E3E6EB` | hairlines |
| `line-strong` | `#C9CFD8` | control borders, pinned-column edges |
| `ink` | `#111827` | text |
| `muted` | `#4B5563` | secondary text |
| `faint` | `#646D7A` | meta, placeholders (≥ 4.5:1 on every surface, verified in Phase 0) |
| `accent` / `-hover` / `-soft` / `-line` / `-ink` | `#2563EB` / `#1D4ED8` / `#EAF0FE` / `#BCD0FB` / `#FFFFFF` | the one interactive colour |
| `good` / `-soft` / `-line` / `-ink` | `#157E3C` / `#EAF7EF` / `#A7DDB9` / `#FFFFFF` | sold, verified, alive |
| `warn` / `-soft` / `-line` / `-ink` | `#B25209` / `#FEF5E7` / `#F2CF93` / `#FFFFFF` | pending, stale, held |
| `bad` / `-soft` / `-line` / `-ink` | `#D52222` / `#FDF0F0` / `#F4B4B4` / `#FFFFFF` | failed, dead, destructive |
| `info` / `-soft` / `-line` | `#6D28D9` / `#F3EEFF` / `#CDB8F5` | sold-and-closed, offered |
| `neutral` / `-soft` | `#5B6472` / `#EEF0F3` | stamps with no verdict |
| `rail` / `rail-raised` / `rail-line` / `rail-ink` / `rail-muted` / `rail-accent` | `#EEF0F4` / `#E4E7EC` / `#D9DDE4` / `#111827` / `#5B6472` / `#1D4ED8` | the sidebar — same neutral family as the page, one step darker, with a border |
| `scrim` | `rgba(17,24,39,0.45)` | the only translucent fill |

### 2.2 Colour — dark

| Token | Value |
|---|---|
| `app` `#0B0D11` · `surface` `#12151B` · `raised` `#181C24` · `sunken` `#0E1116` · `line` `#232833` · `line-strong` `#343B48` |
| `ink` `#E6E8EC` · `muted` `#A4ABB7` · `faint` `#8A92A0` |
| `accent` `#7AA2FF` · `-hover` `#96B5FF` · `-soft` `#172238` · `-line` `#2A3D66` · `-ink` `#0B0D11` |
| `good` `#4ADE80` · `-soft` `#10291A` · `-line` `#1E5A33` · `-ink` `#0B0D11` |
| `warn` `#F5B544` · `-soft` `#2E2410` · `-line` `#6B4F12` · `-ink` `#0B0D11` |
| `bad` `#F87171` · `-soft` `#331B1B` · `-line` `#6E2A2A` · `-ink` `#0B0D11` |
| `info` `#C4B5FD` · `-soft` `#241B3A` · `-line` `#4A3A78` |
| `neutral` `#A4ABB7` · `-soft` `#1A1F28` |
| `rail` `#0A0C10` · `rail-raised` `#141821` · `rail-line` `#1E232D` · `rail-ink` `#E6E8EC` · `rail-muted` `#8A92A0` · `rail-accent` `#7AA2FF` |
| `scrim` `rgba(0,0,0,0.6)` |

Rules: every text token on every surface ≥ 4.5:1 in both themes, checked by a script in Phase 0
(`app/web/scripts/check-contrast.mjs`, reads the tokens, prints the 52 pairs, fails under 4.5).
Text is never dimmed with opacity. Tailwind palette names (`slate-900`, `emerald-400`, `purple-500`)
and hex literals are forbidden in `src/**` and enforced by a grep in `check.py`.

### 2.3 Type, space, radius, elevation, motion

- **Type**: IBM Plex Sans (variable) and Plex Mono stay. The eleven-step pixel scale stays. Roles:
  `2xs` 10 stamps and counts · `xs` 11 meta · `sm` 12 labels, table headings, small controls ·
  `base` 13 body and controls · `md` 14 page titles, dialog and drawer titles · `lg` 16 section
  headings · `xl`–`3xl` figures · `4xl` login code · `5xl` lock clock. Upper case is used in
  exactly one place: the stamp. Tile captions, section labels and menu headings become sentence
  case `sm` medium muted.
- **Space**: 4 px base. Page gutter 16. Panel padding 12. Panel header 36. Gap between panels 12.
  Control heights `sm` 28 · `md` 32 · `lg` 36. Row 36, compact 32. Rail 232 expanded, 56
  collapsed. Top bar 48. Status strip 24. Drawer widths `sm` 480 · `md` 640 · `lg` 800. Modal
  widths `sm` 480 · `md` 640 · `lg` 800 · `xl` 960 · `full` 96 vw.
- **Radius**: `--radius-control` 6 · `--radius-panel` 8 · `--radius-float` 12 · pill 999. Named
  utilities `rounded-control`, `rounded-panel`, `rounded-float`. No other radius in `src/**`.
- **Elevation**: borders only. Panels are flat with a hairline. Menus and popovers carry
  `shadow-pop`; modals and drawers `shadow-float`. No shadow on buttons, pills or tiles.
- **Motion**: `--motion-fast` 120 ms · `--motion-base` 160 ms · `--motion-slow` 220 ms, all
  `cubic-bezier(0.2, 0, 0, 1)`; `transform` and `opacity` only; `prefers-reduced-motion`
  cuts everything but opacity. Keeps: the sliding segment pill, the rolling countdown digit, the
  toast slide, dialog and drawer entrances, toggle travel. Removes: confetti, paper plane,
  stickers' bounce, breathing cards, scanning beam, blinking eyes, pupil tracking, ping rings,
  `animate-pulse` on data, chart draw-in on page open.
- **Icons**: lucide only, through `components/icons.tsx`, stroke 1.75. 16 px in the rail, buttons
  and headers; 14 px in menus and cells; 12 px inside stamps. Every icon-only control has a
  tooltip and an `aria-label`. No emoji glyphs anywhere in the UI.

---

## 3. The shell

```
┌──────────┬───────────────────────────────────────────────────────────────────┐
│ ▣ TG Sell│ Inventory              [page actions]   ⛉  ⌕  ?  🔔  ✕           │ 48
│          ├───────────────────────────────────────────────────────────────────┤
│ Trade    │                                                                   │
│  Dashbd  │                                                                   │
│  Invent●│                       page                                        │
│  Live run│                                                                   │
│  Prices  │                                                                   │
│ Money    │                                                                   │
│ System   │                                                                   │
│          ├───────────────────────────────────────────────────────────────────┤
│ ◉ 🔒 ☾ ⇤ │ ● online :8765 · worker · safe mode on     36 alive / 48 · v0.1.0 │ 24
└──────────┴───────────────────────────────────────────────────────────────────┘
```

- **Rail**: same neutral family as the page, one step darker, 1 px border on its right. Brand
  block 48 px: the flat robot mark at 24 px and "TG Sell" `base` semibold; the "AUTOMATIONS"
  sub-line goes. Groups keep their names (Trade, Money, System) as `xs` medium muted labels. Items
  34 px; the open item is an `accent-soft` pill with `accent` text and a 2 px accent bar on its
  left edge. Badges: `xs` mono count in `rail-raised`. Collapsed: icons with tooltips. Auto-collapses
  below 1280 px, becomes an off-canvas drawer below 1024 px. Foot: person, screen lock, theme,
  collapse, as icon buttons.
- **Top bar**: 48 px, `surface`, hairline below. Left: page title `md` semibold, then the page's
  own state (Inventory's live-run chip). Right: page actions, a divider, then machine state in
  this order: safe-mode shield, search (Ctrl K, icon only, every page), help (icon only), bell,
  stop. "Help" loses its word.
- **Status strip**: 24 px, `sunken`, `xs` mono muted. Left: online dot and port, worker state,
  safe-mode word. Right: alive / accounts, version read from `/health`. No lamps, no hover panel,
  no hard-coded values.
- **System banner** stays for the four conditions it exists for. The vault-key-only claim banner
  becomes one line with its button.
- **Removed**: the `beforeunload` prompt in browser mode (kept only when the window was opened
  in Chromium app mode, where it guards the stop); `CyberCursor.tsx`; the hover diagnostics HUD;
  the second footer component in `ui.tsx`.
- **Welcome dialog**: five rows become five one-line rows with icons; the closing paragraph goes.
- **Command palette, tour, toasts, tooltips**: restyled on tokens, behaviour unchanged. The tour's
  missing `proxy-account` anchor is added on the Proxy tab's primary card.

---

## 4. Shared components (`components/ui.tsx`, `table.tsx`)

| Component | Change |
|---|---|
| `Button` | variants `primary` · `secondary` (renamed from `default`) · `ghost` · `danger` · `link`; sizes 28/32/36; no shadows; icon-leading spacing fixed at 6 px; `loading` keeps width |
| `IconButton` | 32/28; `tone` prop stays; tooltip mandatory |
| `Panel` | new `flush` prop (no radius, border or shadow) replacing the hand-written `rounded-none border-0 shadow-none` in five files; header 36 px; `hint` becomes a tooltip on the title, never inline text; a new `meta` prop carries a short inline fact (a count, an age) |
| `PageHeader` | `md` title; `lead`/`actions`/`tools` unchanged; `subtitle` removed (only the account breadcrumb used it, and that page gets its own header) |
| `Stat` | caption sentence case `sm` medium muted; figure `2xl` mono; breakdown rows `xs`; `active` state is an accent left bar |
| `Pill` | stamp unchanged (mono upper case, 4 px radius); gains `tone="neutral"` default without ring; `size="sm"` 18 px |
| `Segmented` | the sliding pill stays; counts coloured by tone; **never wraps mid-word**: below its container width it scrolls horizontally |
| `Tabs` | 36 px, accent underline; used by every page that has tabs (replaces the hand-rolled bar on the account detail page) |
| `Toggle` | green tick / red cross kept (operator's own reference); 20×36 `sm`, 24×44 `md` |
| `Stepper` (new) | horizontal step strip: number or tick, label, hairline connector; replaces the four copies in Imports, Connect account, Connect proxy and the preview review |
| `Field` | wiring unchanged; hint allowed only as one short line |
| `Callout` | one line by default; `title` only when a second line is needed; no paragraphs |
| `Modal` | header 48 px, body padding 16, footer `sunken`; sizes per §2.3; minimise/fullscreen controls stay for the console only |
| `Drawer` | sizes per §2.3; header carries the subject once; sticky tab strip when tabs are given |
| `ConfirmDialog` | unchanged behaviour; typed phrase only for Clear all data and the bulk sign-out |
| `EmptyState` | icon, one title, one line, one action |
| `DataTable` | toolbar 44 px; `filterPanel` **defaults off** (column menus remain); header menu = filter + hide; selection bar restyled as a `raised` floating bar; totals row and footer unchanged; skeleton rows on the real grid unchanged; horizontal scroll never drops columns; `PageStepper` beside View |
| Removed | `Footer` (ui.tsx), `BrandMark`'s SVG robot with gradients and tracking (replaced by a static flat mark component), `Panel`'s `rise` prop (the arrival animation for a new item in a live list stays, because it reports a change), `.phone-*`, `.journey-*`, `.confetti-*`, `.cheer`, `.code-dots`, all `saba-*` keyframes |

Duplicated helpers consolidated into `components/`: byte formatter, duration formatter, provider
badge, state tone and role label maps, copy button, horizontal stepper.

---

## 5. Pages

Each entry: layout, what goes, what merges, what stays. Anything not named stays as it is.

### 5.1 Dashboard
- Order: alerts and "What is in the way" first, then the five tiles, then the two charts side by
  side (revenue 14 days, inventory mix), then the country ranking. The Getting-started checklist
  stays until done, compact: one line per step, status word, one button.
- Goes: the "Plan a run" and "Open" panel buttons (the tiles already open the same pages); the
  donut legend's mouse-only click; the long "no flagged offers…" sentence.
- Tiles get a one-line hint on hover saying what a click opens. The tile band gets an error state.

### 5.2 Inventory — the working surface
- **Header**: title, search box (320 px), live-run chip when something runs. Right: refresh icon.
- **Tabs** (left to right, conditional ones only when non-empty): Active Stock · [Unverified] ·
  [2FA Waiting] · [Held] · [Offered] · Sold · [**Frozen & banned**] · [Dead] · [Deleted] ·
  [Duplicate] · [Set aside] · All. The merged tab filters `disposition ∈ {frozen, banned}`; the
  stamp on the row still reads *frozen* or *banned*.
- **Toolbar**: tabs · (right) page stepper · rows select · View. The Filters button goes.
- **Columns** unchanged in order and width, with these cell changes: the *Registered* stamp is drawn
  only for `adopted` and the two 2FA outcomes, never for `registered`; the Health cell drops the
  grey "OTHER" provider badge and shows a provider badge only when a provider is known; the Note
  cell's tag reading stays.
- **Banners**: the three long workflow banners (2FA reset, frozen recheck, ready-for-nobody) become
  one-line banners with one button each, drawn only on their own tab.
- **Selection bar**: count · note · **Verify** · **Sell** · More. On the 2FA Waiting tab the bar
  adds *Reset 2FA (7 days)*; on Frozen & banned it adds *Recheck session*. Those two leave the
  More menu and the banners. More keeps: Try a fresh exit · Sign other devices out · Change proxy…
  · Clear all data · Hold back · Put back to sellable · the five fates · Sign out N sold accounts.
- **Row actions**: the hand-sale icon and the `…` menu. The menu loses *Get the login code* and
  *Sign out (record the sale)* (both are the hand-sale drawer, one icon to the left) and keeps:
  Sign other devices out · Change proxy… · Clear all data · Hold back or Release · the five fates
  · Sign out (only on a sold row whose sign-out never completed).
- **Footer**: the sum, as now.
- **Account drawer** (`md`): header = avatar, number, name · handle · id, state pills, country,
  TG Lab and copy icons. One sticky tab strip: Overview · Session · Chats · Activity · Note. The
  "All in One / Single Tab" toggle and its explanation strip go. The three stacked banners (2FA
  reset running, frozen, password wall) become one status line under the readiness pill with its
  one button. Overview = readiness · action row · code panel · sale · facts · conversations.
  Session = device, session file, provenance, sidecar. The "Note & Historical Logs" section becomes
  *Note*: the note as written, Edit, Copy. Footer: Verify now · Sell by hand.
- **Hand-sale drawer** (`md`): kept as the three numbered steps with the deal strip and alerts.
  Cuts: the buyer-select hint, step 2's two sentences (one line: "Telegram sends the code once the
  buyer starts signing in"), the price hint shortened to "Listed $0.40 · 8 m ago", the fate
  section's second sentence. The sign-out checkbox line becomes one line.
- **Sell dialog** (`md`, one column): title "Sell N accounts"; buyer select; account select (only
  when more than one); a four-cell strip: accounts · worth · countries · skipped; the skipped list
  with *Keep sellable only*; the sign-out-at-end switch as a `Toggle` with a one-line label;
  blockers as one `bad` callout; the arming tick naming buyer and count; footer Cancel · Start
  selling N. Goes: the fake phone preview, the "Workflow Routing & Destination" and "Valuation &
  Stock Scope" headings, the auto-settlement and live-runs chips (the select option text says
  "live runs off"), the mascot countdown screen (replaced by the console opening with a
  "Starting…" row), the emergency-stop buttons for *other* runs (they live on the runs board).
- **Run console** (`lg`): header = buyer, account speaking, progress bar, done/total, booked money.
  Body = two columns: the account list (rows: flag · number · stage word · verdict stamp) and the
  conversation panel for the selected account: plain chat bubbles on `sunken`, ours on the right in
  `accent-soft`, the buyer's on the left in `surface`, app notes centred in `xs`; the login code
  stays masked; the short reading of a line is drawn without the emoji the reader adds. Facts under the chat as four `Row`s. Footer: Start another · Close · Stop after
  this account · Emergency stop. No phone frame, no plane, no confetti, no stickers.
- **Runs board**: cards restyled; the `3xl` dead breakpoint removed; past cards lose the Stop
  button they could never draw.
- **Change proxy dialog**: unchanged flow; the two paragraphs become one line each.
- **Clear all data dialog**: unchanged; the list stays, the closing paragraph becomes one line.
- **Unreachable review**: subtitle one line; raw table becomes `DataTable`; gains an error state.

### 5.3 Prices
- Header: title · Refresh all. The freshness strip becomes four compact buyer chips (name, age,
  refresh icon, paste icon) with no leading sentence; one live dot, in the header, not two.
- Matrix panel flush, fills the window; the instruction hint moves to the title's tooltip.
- Below: Price moves and the country chart side by side from 1280 px, stacked under it; each
  280 px tall. Chart chips become a single country select.
- Buyer price-list drawer (`md`): list restyled; the three-sentence footer becomes one line.
- Paste modal: title uses the buyer's display name; subtitle one line.

### 5.4 Sales
- Toolbar: account select · range segmented (right). The "Show which sales" segmented goes; the
  four tiles are the filter (pressing one filters, pressing it again clears).
- Tiles restyled per `Stat`. Charts 220 px. Table panel 620 px, unchanged columns; Account column
  filter stays but the Filters button is off; the "Show N more" strip stays.
- Reconcile modal: icon ListChecks (matches its trigger); hints one line.

### 5.5 Buyers
- The four-tile count row goes. Toolbar: account select (when more than one).
- Cards: header = name, handle with copy, Active/Paused stamp; body = four figures (Sales, Offers,
  Prices, 24 h) on one row; one row of facts as plain text, not chips (transport · window · sign-out
  · balance); the "Reachable via" line only when it is not the default account; footer = Configure
  · Markers · Details icon buttons and the two switches (live runs, auto-settle) as `Toggle`s with
  short labels. Health opens from the connection stamp only.
- Add buyer: four steps on the shared `Stepper`; the preset notes shortened to one line; the
  template rows become buttons.
- Markers, Details (becomes a Drawer), Delete, Edit: restyled; prose cut to one line each; the six
  undefined colour classes fixed.

### 5.6 Imports
- Page: `IncomingDeliveriesCard` (one-line header, Accept · Dismiss), then *Take delivery* with the
  shared `Stepper`, then History. The single-tab "History" bar goes; the View menu sits in the
  panel header.
- Step 1: folder field · note field · Pre-scan · Import without pre-scan; one drop zone line with
  Choose ZIP · Choose folder; the recent-deliveries select. Field hints become placeholders.
- Review: four tiles · one verdict line · group chips · table · *What happens next* as the
  `Stepper` · Back · Import. Callouts cut to one line each.
- After: verdict line · four tiles · health scan · footer. *Open these accounts* appears once.
- Report modal (`lg`): same cuts; the inline raw button becomes a link; raw table → `DataTable`.
- Health scan gains an error state.

### 5.7 Connects — Telegram accounts
- Cards: header = avatar, label, state stamp, handle · number · id; balance figure; four counts
  on one row; buyers reached as stamps; one line "checked 3 m ago · next in 12 m"; footer = Open
  · Sync · Buyers · Scan as icon buttons, Delete, More. Duplicates removed: scan, delete and
  import-history exist once each (menu).
- Account detail page: a real `PageHeader` with a back link and the account name; `Tabs`;
  Overview loses the five-count strip (the counts are on the card and on the Conversations tab);
  the header keeps Sync and Reconnect once; buyer history is reached from its tab; "open chat" is
  one button per buyer row. Raw selects become `selectClass`; raw tables become `DataTable`.
- Conversation drawer: a real `Drawer` (`lg`) on app tokens in both themes: header = chat title,
  type, members; body = bubbles on `sunken`; footer = reply box. The call buttons, mic, emoji and
  sticker sheets, bot quick-commands and attach sheet go; Export, Follow and Save stay in the menu.
- Connect account modal: shared `Stepper`; the three-bullet intro becomes one line.

### 5.8 Connects — Proxy
- One `ProviderCard` component for Kookeey and NodeMaven: name, state stamp, gateway, four
  figures (in pool, answering, failing, untested), Connect or Edit, Check exits, Disconnect. The
  "default route" local flag, the balance widget's tooltip table, the Developer-ID tiles, the
  latency tester, the "Session Routing & Vault Matrix" tiles and the workflow guide go.
- The Exits table moves here under the cards (its header already redirects here); the Activity
  page's copy of it goes. Check exits exists once.
- Connect proxy modal: shared `Stepper`; vendor switch is a `Segmented`; the wrong "NodeMaven
  verified" headline fixed; the dangling "list below" sentence goes.

### 5.9 TG Lab
- Two columns from 1024 px, stacked below with the list capped at 40 vh. Left: `SearchInput`,
  `Segmented` status filter, the selected account card, the list. Right: with no client chosen, two
  cards; with one, the client panel. Open exists once per client panel; copy number, copy code and
  reveal 2FA exist once, in the account card. Status paragraphs become one line each. The 2FA batch
  panel keeps its consent line. All palette colours and the gradient go; raw buttons become
  `Button`; the list gains an error state.

### 5.10 Users, Audits, Settings, Account, Gate
- **Users**: toolbar and table restyled; the drawer gets an error state; the footnote one line.
- **Audits & Logs**: one tab, the log. The Proxy Exits tab and the "Audit Reports" placeholder go.
  The toolbar entity select goes (the column filter does it). Raw `<pre>` detail stays.
- **Settings**: Site Settings rows become compact: name · control on one line, the description as
  a tooltip on the name, the environment-variable name in that tooltip. Section headers `lg`.
  Lanes raw table → `DataTable`; the invisible `warn-ink` text fixed. API keys: one table
  (`DataTable`), one address line with copy, the tunnel panel as one row with one button and a
  state stamp, the whole integration guide replaced by one "Copy upload link" and one link to
  `/api/docs`. Scheduled work unchanged.
- **My account**: identity band, `Tabs` (Profile · Security · Login activity · Device access), the
  empty-seat text one line, cards restyled; the "Device access" summary panel on Profile goes
  (the tab is the home).
- **Gate and lock**: same flows; card 480 px, flat mark, `Stepper` for setup, `Button lg`; the
  "Secure Local Node" pill and the duplicate unlock path go. The lock screen's clock uses `5xl`.
- **First-run permissions**: uses the app's `Toggle`, `Button` and toasts; tokens only.

---

## 6. Responsive rules

| Width | Rail | Layouts | Tables | Overlays |
|---|---|---|---|---|
| ≥ 1440 | expanded | as drawn | all columns | sizes per §2.3 |
| 1280–1439 | expanded | as drawn | scroll sideways | as drawn |
| 1024–1279 | collapsed to icons | two-column grids stay two columns | scroll sideways | drawers `md` max |
| < 1024 | off-canvas drawer with a top-bar menu button | every grid one column; side-by-side panels stack | scroll sideways; pinned first and last columns | modals and drawers full width |

Segmented bars and tab strips scroll horizontally; they never wrap. Buttons in a row wrap onto a
second row rather than overflow. Fixed-height panels on Prices and Sales drop their height below
1024 and grow with content. Nothing uses `h-screen`; the shell owns the viewport.

---

## 7. Copy rules

- One line per control, label or hint. Explanations are tooltips.
- Sentence case everywhere except stamps. Buttons name the act: *Start selling 9*, *Save and
  verify*, *Record sale*.
- No internal identifiers, decision numbers, protocol names or environment-variable names on the
  page. No emoji in the app's own chrome; a buyer's message is shown as the buyer wrote it.
- Empty states: one title, one line, one action. Errors: what failed and what to do, with Retry.

---

## 8. Verification and gates

- `tsc -b --noEmit`, `vite build`, `node --test` stay green at every phase.
- `check-contrast.mjs` passes 52 pairs per theme.
- A grep gate (`app/web/scripts/style-gate.mjs`, run from `check.py`) fails on `#[0-9a-fA-F]{6}`,
  `gradient`, Tailwind palette names, `text-[`, `rounded-[`, `animate-pulse`, `uppercase`,
  `h-screen` and native `title=` under `app/web/src`. Its allow-list starts with every file that
  fails today and must be empty when the work is done.
- Every page is screenshotted on the demo instance (`scripts/serve_demo.py --seed`, port 8766) in
  both themes at 1024, 1440 and 1920 before a phase is called done, and the images are compared
  by eye against this spec.
- Existing behaviours that must not regress, checked by hand on the demo: ticking rows and
  selling, the arming tick and Enter, the run console reading a run, the hand-sale drawer
  reserving and releasing, import pre-scan and import, the Change proxy picker, the screen lock,
  the tour's eleven stops.

---

## 9. Phases

| Phase | Scope | Done when |
|---|---|---|
| 0 | tokens, radii, motion, icons, contrast script, grep gate, flat mark, shell (rail, top bar, status strip, banner, welcome, `beforeunload`) | every page renders on the new tokens with no visual breakage; both themes pass contrast |
| 1 | shared components: Button, Panel flush, Stat, Segmented scroll, Tabs, Stepper, Modal, Drawer, DataTable toolbar, selection bar | component changes applied and every page compiles |
| 2 | Inventory: tabs merge, toolbar, columns, banners, selection bar, row menu, drawer, hand-sale, Sell dialog, console, runs board, dialogs | §5.2 matches the screenshots |
| 3 | Dashboard, Prices, Sales, Buyers | §5.1, §5.3–5.5 |
| 4 | Imports, Connects accounts and detail, conversation drawer, Proxy, modals | §5.6–5.8 |
| 5 | TG Lab, Users, Audits, Settings, Account, Gate, first run | §5.9–5.10 |
| 6 | responsive pass at three widths, copy pass, dead-code removal, docs (`UI-UX.md` §10 rewritten) | §6, §7, §8 |
| 7 (optional) | virtualised Inventory and Sales tables, memoised rows | 2,000 rows scroll at 60 fps on the operator's machine |

Each phase is one or more commits on `dev`, verified on the demo instance before the next starts.
