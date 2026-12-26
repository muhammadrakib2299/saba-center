/**
 * The tour, as content.
 *
 * Each stop names a screen and an anchor (`data-tour`), and says three things in plain
 * words: what this is, what it needs before it will work, and what it must never do.
 * The order is the order the work happens in — connect both accounts, import, inventory,
 * price, buyers, then live.
 *
 * Brought up to the project on 2026-10-08 (todo.md §10): the proxy account has a stop of its
 * own, between the Telegram account and the import whose scan dials through it; the Telegram
 * stop names the buyer bots and finally has an anchor (`profile-accounts` was never on
 * the page, so the card waited three seconds and sat centred); and *before you go live* says
 * the tick and the switch (one since D266) that replaced the typed name and the rehearsal.
 */

import type { TourStep } from "../../components/tour";

export const MAIN_TOUR: TourStep[] = [
  {
    title: "Welcome to Saba Center",
    body: (
      <p>
        Accounts become recorded sales at the best price, and an account is signed out{" "}
        <strong className="text-ink">only after a buyer confirmed a sale</strong>.
      </p>
    ),
  },
  {
    target: "nav",
    placement: "right",
    title: "Three groups, in the order you use them",
    body: (
      <p>
        <strong className="text-ink">Trade</strong> is the day's work, <strong className="text-ink">Money</strong> what
        came in, <strong className="text-ink">System</strong> the machinery; <kbd className="kbd">Ctrl</kbd>+
        <kbd className="kbd">B</kbd> collapses the rail.
      </p>
    ),
  },
  {
    // `?tab=accounts`, not bare `/profile`: coming Back from the proxy stop, the bare path
    // matches and the tour would stay on the Proxy tab, where this anchor is not drawn.
    route: "/profile?tab=accounts",
    target: "profile-accounts",
    placement: "bottom",
    title: "Step 1 · Connect your own Telegram account",
    body: <p>Prices are read and offers sent through it, so the buyer bots must already be in its chats.</p>,
  },
  {
    route: "/profile?tab=proxy",
    target: "proxy-account",
    placement: "bottom",
    title: "Step 2 · Connect the proxy account",
    body: <p>Every imported account dials Telegram through an exit built from a kookeey or NodeMaven account, whichever its file names; without either, nothing can be verified or sold.</p>,
  },
  {
    route: "/imports",
    target: "import-form",
    placement: "bottom",
    title: "Step 3 · Import the account files",
    body: (
      <p>
        Point at a folder of <code className="font-mono text-sm">.session</code> +{" "}
        <code className="font-mono text-sm">.json</code> pairs; <strong className="text-ink">Preview</strong> scans
        before anything is copied.
      </p>
    ),
  },
  {
    route: "/inventory",
    target: "inventory-table",
    placement: "top",
    title: "Step 4 · Inventory is the working surface",
    body: (
      <p>
        In <strong className="text-ink">Active</strong>, tick what is proved alive and press{" "}
        <strong className="text-ink">Sell</strong>; every other row carries its reason.
      </p>
    ),
  },
  {
    route: "/inventory",
    target: "table-actions",
    placement: "left",
    title: "Selling one account by hand",
    body: (
      <p>
        <strong className="text-ink">Sell by hand</strong> copies the number, reads the login code, and records the
        sale.
      </p>
    ),
  },
  {
    route: "/prices",
    target: "prices-matrix",
    placement: "top",
    title: "Step 5 · Prices decide where stock goes",
    body: <p>One column per buyer, one row per country; each account goes to whoever pays most.</p>,
  },
  {
    route: "/buyers",
    target: "buyers-grid",
    placement: "top",
    title: "Buyers are configuration, not code",
    body: (
      <p>
        <strong className="text-ink">Markers</strong> turn a buyer's replies into verdicts; the Live runs switch
        decides whether runs sell to it.
      </p>
    ),
  },
  {
    route: "/settings?tab=site",
    target: "settings-safety",
    placement: "bottom",
    title: "Before you go live",
    body: (
      <p>
        <strong className="text-ink">Safe mode</strong> stays on: only a sale you confirmed can sign an account out.
      </p>
    ),
  },
  {
    route: "/dashboard",
    target: "help-menu",
    placement: "bottom",
    title: "You can always come back here",
    body: (
      <p>
        This tour and the checklist live under <strong className="text-ink">Help</strong>;{" "}
        <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">K</kbd> jumps anywhere.
      </p>
    ),
  },
];
