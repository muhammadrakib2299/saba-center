# Behaviour checks

Headless checks for component behaviour this project has no frontend test framework to hold.
Each one loads the compiled components (the design-sync bundle, `ds-bundle/_ds_bundle.js`) in
Chromium and drives them with the keyboard and mouse.

Run from `app/web/`, after a design-sync build (`node .ds-sync/package-build.mjs ...`):

    cp .design-sync/checks/*.mjs .ds-sync/ && node .ds-sync/check-focus.mjs

They import Playwright and the bundle's static server from `.ds-sync/`, which is why they are run
from there. Exit code 0 is green. Each file names the SESSION section it verifies.

Six run against the seeded demo instance (`scripts/serve_demo.py --seed`) instead, because
they ask about real screens with real rows in them:

- `check-clipped.mjs <base-dist>`: text cut off now that was not before, comparing the working
  build with a base build of the committed tree (its header says how to make one). Text that was
  already cut and is now a few pixels longer is listed but does not fail it.
- `check-names.mjs <base-dist>`: controls whose accessible name is empty now and was not before,
  read from Chrome's own accessibility tree. A native `title` was a name of last resort, so
  moving titles into tooltips can take a name away (§251).
- `check-tooltip.mjs`: the tooltip's behaviour on live screens — hover, keyboard, Escape inside
  a drawer, a disabled menu item's reason, nested triggers, touch, and no native `title` left.
- `check-forms.mjs`: every `Field` on the screens that hold one, as the accessibility tree reads
  it (named by its label alone, described by its hint), a group of checkboxes, and a real
  mismatch marking, announcing and colouring the box (§253).
- `check-motion.mjs <base-dist>`: every animation that starts while twelve screens open, in both
  builds; at most one entrance a screen, and a chart asked for another range still draws in (§254).
- `check-keyboard.mjs`: the real keyboard on live screens — tabs, a segmented control, a row's
  menu (open, move, type a letter, Escape, Tab, a disabled item), the View menu's switches, the
  notices panel, and a copy button that was only ever shown on hover (§252).
