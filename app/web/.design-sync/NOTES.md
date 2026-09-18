# design-sync notes: TG Sell web app

Everything here is run from `app/web/` (the config home). The repo root is a Python project;
the design system is the web app's shared component layer, `app/web/src/components/`.

## How this repo is shaped for the converter

- **There is no component-library package.** `.design-sync/package/` is a sync-only package the
  converter treats as the DS: `index.ts` re-exports the shared components by name (pages, the
  router/API-bound shell pieces and `Tip` stay out), `tsconfig.json` emits declarations with the
  app's own compiler options, and `build.mjs` compiles the stylesheet. The app never imports it.
- **`buildCmd` = `node .design-sync/package/build.mjs`.** It writes `package/dist/types/**` (tsc,
  declarations only) and `package/dist/ledger.css`: the app's own `src/styles.css` compiled by the
  app's own `@tailwindcss/node`, against every class in `src/` and `.design-sync/previews/`, plus a
  safelist of layout utilities (token colours in every role, spacing, flex/grid, the px type steps,
  radii). `@font-face` rules are stripped there; the fonts ship through `cfg.extraFonts` instead
  (IBM Plex Sans Variable with the width axis, IBM Plex Mono 400/500/600, 21 faces).
- **The declarations mirror from `app/web`:** `types` is `dist/types/.design-sync/package/index.d.ts`,
  components land in `dist/types/src/components/`. Keep `rootDir` at `../..`.
- **`--node-modules ./node_modules`** (the app's). `cfg.entry` points at `package/index.ts`; esbuild
  bundles the TypeScript source directly.

## Order of operations

1. Re-copy the staged converter into `.ds-sync/` and install its deps there:
   `npm i esbuild ts-morph @types/react playwright@1.62.0` (isolated from the app's lockfile).
2. `node .design-sync/package/build.mjs`: **again after any preview edit**, because Tailwind
   only generates classes it has seen. A class used only in a new preview does not exist until
   this runs.
3. `node .ds-sync/package-build.mjs --config .design-sync/config.json --node-modules ./node_modules --out ./ds-bundle`
4. `node .ds-sync/package-validate.mjs ./ds-bundle`, `node .ds-sync/package-capture.mjs --out ./ds-bundle`
5. A change to `cfg.overrides` needs step 3 before `lib/preview-rebuild.mjs` accepts it (`[CONFIG_STALE]`).

## Environment

- **Playwright 1.62.0 pins chromium-1234**, which is cached in `%LOCALAPPDATA%\ms-playwright`
  (1223 is also there = 1.60.0). Nothing needs downloading.
- npm 11 skips esbuild's postinstall under its allow-scripts policy; esbuild runs fine without it.
- **Windows locks a directory a shell is sitting in.** A shell whose cwd is inside `ds-bundle/`
  makes the next build fail `EPERM` on `rm`. Stay in `app/web/`.
- The repo's own notes say this machine has 8 GB and Node cannot allocate with Chrome open
  (§164); run the heavy steps one at a time.

## Config decisions, and why

- **`componentSrcMap` pins 41 components to their files** because `ui.tsx` holds ~50 components
  in one file and the fuzzy finder only matches `<Name>.tsx`. The pins exist to pick up each
  component's leading JSDoc for its `.prompt.md`. **`Stat`, `EmptyState` and `SkeletonText` are
  deliberately not pinned:** a `/* ==== section */` banner sits directly above each, and the
  converter's `leadingJsdoc` then walks back to the previous `/**` and returns source code as the
  description. Components with no JSDoc directly above them were left unpinned; a pin would add
  nothing. Check with a probe before adding a pin (see `.cache/`-free recipe: import
  `leadingJsdoc` from `.ds-sync/lib/common.mjs` and print it per component).
- **`docs/<Name>.md` are frontmatter-only stubs** (`category`, `keywords`). The category gives the
  group; the empty body keeps each `.prompt.md` synthesized from JSDoc + props + the preview's own
  examples. A non-empty body would replace the examples.
- **`dtsPropsFor` covers 20 components.** The extractor drops the React namespace (bare
  `ReactNode`, `CSSProperties`), leaves generic `T` dangling (`Tabs`, `Segmented`, `DataTable`),
  can't reach the app's own types (`Point`, `Column`, `SaleLike`, `FilterChip`, `ChartSeries`),
  and filters the DOM props callers actually pass (`Button`'s `disabled`, `onClick`, `type`).
  `Icon` gets the Lucide props its members take. Every emitted `.d.ts` must pass a real type
  check: `tsc -p .design-sync/.cache/dtscheck` (tsconfig: include
  `../../../ds-bundle/components/**/*.d.ts`, `typeRoots` `../../../node_modules/@types`,
  `types: []`, `strict`). It was clean at the last sync.
- **Provider: `ThemeProvider` > `ToastProvider`**, the order `App.tsx` mounts them.
- **Card modes:** single for everything that portals to `<body>` (Modal, Drawer, ConfirmDialog,
  the open Dropdown, ToastProvider); column for full-width pieces; `Split` and `DataTable` get a
  wider viewport so they are drawn above the 1024px breakpoint where they stop stacking.
  `Segmented` went to column after validate flagged `[GRID_OVERFLOW] wide` on `WithCounts`.
- **`totals` and row selection may share a preview** since SESSION §247: the selection bar
  measures the totals row and the footer strip and rises above whichever it would cover
  (`checks/check-table-bar.mjs`). Before that it floated over the sum.

## Preview conventions (the .tsx are also the design agent's examples)

- Previews import from `"tgsell-ui"` and type-check against the real signatures:
  `tsc -p .design-sync/previews`.
- **One-off sizes are inline `style`, not arbitrary classes.** `h-[240px]` only exists if the app
  or a preview already used it; `style={{ height: 240 }}` always works, and it is the pattern the
  design agent should copy.
- Numbers are fictional: the 555 ranges, and `+44 7700 900xxx` (Ofcom's drama range).
- Panels are shown on the app's ground (`bg-app p-3`), the way pages place them.
- **Never call `setTheme` in a preview.** It persists `tgsell.theme` to localStorage on the
  capture origin, and every later card would render dark through the provider.
- The `Dropdown` `Open` story clicks its own trigger on mount (`OpenedForThePreview`); nothing else
  simulates input.

## Known render warns (triaged, not new)

- `[FONT_MISSING] "IBM Plex Sans", "Cascadia Mono"`: both are **fallback** names in the app's
  font stacks (`"IBM Plex Sans Variable", "IBM Plex Sans", …` and `"IBM Plex Mono", "Cascadia Mono", …`).
  The primary families ship with their files and were verified loaded in headless Chromium
  (`document.fonts`: IBM Plex Sans Variable 100–700 75–100%, IBM Plex Mono 600). Nothing renders
  in a substitute.

## Found in the app while syncing (not sync problems)

- `toast.tsx` used a `toast-in` class that `styles.css` never defined, so toasts had no entrance
  motion. Fixed in SESSION §246 (`checks/check-toast.mjs`).
- The app's own Vite build scanned `app/web` for Tailwind classes, `.design-sync/previews/`
  included, so a class used only in a preview landed in the app's CSS. Since §250 `styles.css`
  says `@source not "../.design-sync"`; the sync's own build scans the previews itself.

## Re-sync risks

- **`dtsPropsFor` is hand-written.** When a component's props change in `src/components/`, its body
  here goes stale silently. Diff `src/components/{ui,table,charts,sale,PriceChart}.tsx` since the
  last sync against the 20 bodies before trusting them.
- **`index.ts` is a list somebody chose.** A new shared component is not synced until it is added
  there (and to `docs/` with a category, and given a preview).
- The safelist in `build.mjs` names token families from `styles.css`; a new token needs adding.
- The type steps in the safelist are the app's named scale (`text-2xs` … `text-5xl`, §250); a new
  step in `styles.css` needs adding there. The app's own Tailwind scan skips `.design-sync/`
  (`@source not` in `styles.css`), so nothing written here leaks into the app's stylesheet.
- Playwright is pinned to the cached Chromium build; a cache clean-out means installing the
  browser for 1.62.0 or re-pinning.
- Chart previews animate in (bars grow, lines draw, up to ~700ms); the capture fires ~500ms after
  load and only waits for fonts, so a sheet can catch a line mid-draw (AreaLine did). Confirm with
  a delayed 2x Playwright capture rather than editing the preview; the throwaway helper used for
  that lives in the gitignored `.design-sync/.cache/zoom.mjs` (run it from `.ds-sync/`, env
  `WAIT_MS=1800`), and is easy to rewrite if a clean clone lacks it.
- `package-capture.mjs` freezes the page clock at 2024-05-15T12:00Z. Previews compute every time
  relative to `Date.now()`, so countdowns and "ago" labels stay right; absolute dates on the
  sheets read May 2024 and read today's date live in the product.
- Only light mode is graded. Dark tokens exist only on `:root`, so a card cannot show both. Dark
  was spot-checked once by hand (Page, DataTable, Toggle, Flag) in a fresh browser context with
  `tgsell.theme=dark` set by an init script (`.design-sync/.cache/dark.mjs`, gitignored); it
  rendered correctly. Nothing re-checks it on a re-sync.

## State at the end of the first sync (2026-09-18)

- 73 components, all with authored previews, all graded good; render check 73/73 clean; the
  final driver run carried all 73 grades forward with none cleared.
- Built locally only: the claude.ai/design login was not available, so nothing is uploaded and
  there is no `projectId` yet. The first upload is a first-sync upload into a new project.
