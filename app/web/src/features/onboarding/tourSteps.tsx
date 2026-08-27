/**
 * The tour, as content.
 *
 * Each stop names a screen and an anchor (`data-tour`), and says three things in plain
 * words: what this is, what it needs before it will work, and what it must never do.
 * The order is the order the work happens in — connect, import, verify, price, dry run,
 * then live.
 */

import type { TourStep } from "../../components/tour";

export const MAIN_TOUR: TourStep[] = [
  {
    title: "Welcome to TG Sell Automations",
    body: (
      <>
        <p>
          This app turns a folder of registered Telegram accounts into{" "}
          <strong className="text-ink">recorded sales at the best available price</strong>.
          It reads every buyer's price list, routes each account to whoever pays most, talks
          to the buyer bots for you, and keeps the books in cents.
        </p>
        <p className="mt-2">
          One rule underneath everything: an account is signed out — which deletes it —{" "}
          <strong className="text-ink">only after a buyer has confirmed a sale</strong>, and
          never because a program misread a sentence. Two minutes of tour, eleven stops.
        </p>
      </>
    ),
  },
  {
    target: "nav",
    placement: "right",
    title: "Three groups, in the order you use them",
    body: (
      <>
        <p>
          <strong className="text-ink">Trade</strong> is the day's work — stock, selling,
          prices. <strong className="text-ink">Money</strong> is what came in and from whom.{" "}
          <strong className="text-ink">System</strong> is the machinery: imports, the audit
          log, your own Telegram accounts, and settings.
        </p>
        <p className="mt-2">
          The badges are live: things waiting for you on Sell, files in quarantine on
          Imports. Press <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">B</kbd> to
          collapse the rail.
        </p>
      </>
    ),
  },
  {
    route: "/profile",
    target: "profile-accounts",
    placement: "bottom",
    title: "Step 1 · Connect your own Telegram account",
    body: (
      <>
        <p>
          The app sells <em>from</em> your account: prices are read through it every hour and
          every offer to a buyer bot is sent from it. Nothing works until one is connected.
        </p>
        <p className="mt-2">
          The buyer bots — <code className="font-mono text-[11.5px]">@TGLionAPI_bot</code>,{" "}
          <code className="font-mono text-[11.5px]">@tg_get2_bot</code>,{" "}
          <code className="font-mono text-[11.5px]">@Virtual_Nuumberr_bot</code> — must already be
          in that account's chats. The login code arrives inside your Telegram app; it is used
          once and never stored.
        </p>
      </>
    ),
  },
  {
    route: "/imports",
    target: "import-form",
    placement: "bottom",
    title: "Step 2 · Import the account files",
    body: (
      <>
        <p>
          Point at any folder of <code className="font-mono text-[11.5px]">.session</code> +{" "}
          <code className="font-mono text-[11.5px]">.json</code> pairs — the registrator's output,
          a delivery folder, a USB stick. Files are copied into the vault, never moved.
        </p>
        <p className="mt-2">
          <strong className="text-ink">Preview</strong> scans first: numbers already held are
          reported as duplicates, half-pairs as orphans, broken files as unreadable — before a
          single byte is copied. After the import every new account is dialled to prove it
          still signs in, and its proxy exit is checked.
        </p>
      </>
    ),
  },
  {
    route: "/inventory",
    target: "inventory-table",
    placement: "top",
    title: "Step 3 · Inventory is the working surface",
    body: (
      <>
        <p>
          Every account with its country, state, health and what it is worth at today's best
          price. Search, the quick tabs and <strong className="text-ink">Filters</strong> narrow
          it; <strong className="text-ink">View</strong> chooses columns and density.
        </p>
        <p className="mt-2">
          Only <strong className="text-ink">sellable</strong> accounts — proved alive, not held —
          can enter a run. Everything else is a reason, never a guess.
        </p>
      </>
    ),
  },
  {
    route: "/inventory",
    target: "table-actions",
    placement: "left",
    title: "Selling one account by hand",
    body: (
      <>
        <p>
          The actions column is for doing it yourself in a buyer's bot or app:{" "}
          <strong className="text-ink">copy the number</strong>, paste it to the buyer, and when
          the buyer signs in, <strong className="text-ink">get the login code</strong> — the app
          reads it from the account's own Telegram and shows it to you.
        </p>
        <p className="mt-2">
          Then record the sale so the books stay right. If the buyer needs the account signed
          out to pay (TG GET does), that runs through the same protected door as an automated
          run.
        </p>
      </>
    ),
  },
  {
    route: "/prices",
    target: "prices-matrix",
    placement: "top",
    title: "Step 4 · Prices decide where stock goes",
    body: (
      <>
        <p>
          One column per buyer, one row per country: what each pays, how many they still want
          (×n), and which is best. Refreshed hourly through your account; a stale price is
          shown with its age, never silently trusted.
        </p>
        <p className="mt-2">
          Routing to the best payer per country is worth more than anything else here — on the
          first real stock it was +12% over the better single buyer.
        </p>
      </>
    ),
  },
  {
    route: "/sell",
    target: "sell-matrix",
    placement: "top",
    title: "Step 5 · Sell — dry run first, always",
    body: (
      <>
        <p>
          Click a price to plan a run. The mode defaults to{" "}
          <strong className="text-ink">dry run</strong>: the buyer is really talked to and every
          reply is recorded, but nothing is signed out. Read the transcripts.
        </p>
        <p className="mt-2">
          A <strong className="text-ink">live</strong> run needs safe mode off, a reviewed dry
          run for that buyer, and a confirmation naming the exact accounts. Each confirmed sale
          then signs that account out — that is what makes TG GET pay.
        </p>
      </>
    ),
  },
  {
    route: "/buyers",
    target: "buyers-grid",
    placement: "top",
    title: "Buyers are configuration, not code",
    body: (
      <>
        <p>
          Each buyer is a row: handle pinned to a peer id, how it is talked to, and the{" "}
          <strong className="text-ink">markers</strong> that turn its replies into verdicts —
          “Congrats … Add 1$” is sold, “Freeze … No Add” is rejected.
        </p>
        <p className="mt-2">
          Test a marker against every stored reply before saving; the tester says how many past
          replies would newly count as a sale. Saving turns live runs off until a dry run is
          reviewed again.
        </p>
      </>
    ),
  },
  {
    route: "/settings?tab=safety",
    target: "settings-safety",
    placement: "bottom",
    title: "Before you go live",
    body: (
      <>
        <p>
          <strong className="text-ink">Safe mode</strong> is on by default: no code path can sign
          an account out. Turn it off deliberately, per session, when you are ready — the banner
          at the top of every screen shows which state you are in.
        </p>
        <p className="mt-2">
          The checklist on the Dashboard tracks the six steps to the first live sale. Everything
          the app does is in the Activity log, with the before and after.
        </p>
      </>
    ),
  },
  {
    route: "/dashboard",
    target: "help-menu",
    placement: "bottom",
    title: "You can always come back here",
    body: (
      <>
        <p>
          This tour, the getting-started checklist, a walkthrough of how a sale works and the
          keyboard shortcuts all live under <strong className="text-ink">Help</strong>.
        </p>
        <p className="mt-2">
          <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">K</kbd> jumps to any screen or
          finds a number. That's the tour — go and connect your account.
        </p>
      </>
    ),
  },
];
