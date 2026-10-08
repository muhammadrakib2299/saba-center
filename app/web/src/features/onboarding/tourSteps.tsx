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
 * stop names all four buyer bots and finally has an anchor (`profile-accounts` was never on
 * the page, so the card waited three seconds and sat centred); and *before you go live* says
 * the tick and the two switches that replaced the typed name and the rehearsal.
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
          <strong className="text-ink">System</strong> is the machinery: imports,{" "}
          <strong className="text-ink">Connects</strong> — your own Telegram accounts and the
          proxy account — who else may sign in (Users, for owners and admins), settings, and the
          activity log. Your own account is the first icon at the foot of the rail.
        </p>
        <p className="mt-2">
          The badges are live: numbers ready to sell on Inventory, files in quarantine on
          Imports. Press <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">B</kbd> to
          collapse the rail.
        </p>
      </>
    ),
  },
  {
    // `?tab=accounts`, not bare `/profile`: coming Back from the proxy stop, the bare path
    // matches and the tour would stay on the Proxy tab, where this anchor is not drawn.
    route: "/profile?tab=accounts",
    target: "profile-accounts",
    placement: "bottom",
    title: "Step 1 · Connect your own Telegram account",
    body: (
      <>
        <p>
          The app sells <em>from</em> your account: prices are read through it and every offer
          to a buyer bot is sent from it. Nothing works until one is connected.
        </p>
        <p className="mt-2">
          The buyer bots — <code className="font-mono text-sm">@TGLionAPI_bot</code>,{" "}
          <code className="font-mono text-sm">@tg_get2_bot</code>,{" "}
          <code className="font-mono text-sm">@STTAR1_BOT</code> and NewOne's{" "}
          <code className="font-mono text-sm">@Virtual_Nuumberr_bot</code> — must already be in
          that account's chats. The login code arrives inside your Telegram app; it is used once
          and never stored.
        </p>
      </>
    ),
  },
  {
    route: "/profile?tab=proxy",
    target: "proxy-account",
    placement: "bottom",
    title: "Step 2 · Connect the proxy account",
    body: (
      <>
        <p>
          Every imported account dials Telegram through a kookeey exit, and every exit is built
          from one identity — the security name and pass on kookeey's Security page. Without it
          the gateway refuses every dial, and nothing can be verified or sold.
        </p>
        <p className="mt-2">
          <strong className="text-ink">Connect proxy account</strong> tests it against the
          gateway before keeping it, seals it in the vault, and uses it from the very next dial —
          no file, no restart. One in <code className="font-mono text-sm">.env</code> works too;
          connected here, it outranks it. Below the card: every exit in service, and whether it
          answers.
        </p>
      </>
    ),
  },
  {
    route: "/imports",
    target: "import-form",
    placement: "bottom",
    title: "Step 3 · Import the account files",
    body: (
      <>
        <p>
          Point at any folder of <code className="font-mono text-sm">.session</code> +{" "}
          <code className="font-mono text-sm">.json</code> pairs — the registrator's output,
          a delivery folder, a USB stick. Files are copied into the vault, never moved.
        </p>
        <p className="mt-2">
          <strong className="text-ink">Preview</strong> scans first: numbers already held are
          reported as duplicates, half-pairs as orphans, broken files as unreadable — before a
          single byte is copied. After the import every new account is dialled through its own
          exit to prove it still signs in; one whose file says a cloud password stands that
          nobody handed over goes straight to <strong className="text-ink">2FA Waiting</strong>{" "}
          instead.
        </p>
      </>
    ),
  },
  {
    route: "/inventory",
    target: "inventory-table",
    placement: "top",
    title: "Step 4 · Inventory is the working surface",
    body: (
      <>
        <p>
          Every account with its country, state, health and what it is worth at today's best
          price. The tabs are its states — Active Stock, 2FA Waiting, Sold and the fates — and
          search, <strong className="text-ink">Filters</strong> and{" "}
          <strong className="text-ink">View</strong> narrow and shape the rest.
        </p>
        <p className="mt-2">
          Only Active Stock that is proved alive and not held can be sold: tick the rows and
          press <strong className="text-ink">Sell</strong>, or sell one by hand. Everything else
          carries its reason, never a guess.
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
          <strong className="text-ink">Sell by hand</strong>, in the actions column, is for doing
          it yourself in a buyer's bot or app: copy the number, paste it to the buyer, and when
          the buyer signs in, <strong className="text-ink">get the login code</strong> — the app
          reads it from the account's own Telegram and shows it to you.
        </p>
        <p className="mt-2">
          Then record the sale so the books stay right. Every buyer here pays only once our
          session is gone, and that sign-out runs through the same protected door as an
          automated run.
        </p>
      </>
    ),
  },
  {
    route: "/prices",
    target: "prices-matrix",
    placement: "top",
    title: "Step 5 · Prices decide where stock goes",
    body: (
      <>
        <p>
          One column per buyer, one row per country: what each pays, how many they still want
          (×n), and which is best. The buyers' channels are read every minute and their bots
          asked every hour, through your account; a stale price is shown with its age, never
          silently trusted.
        </p>
        <p className="mt-2">
          Routing to the best payer per country is worth more than anything else here — on the
          first real stock it was +12% over the better single buyer.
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
          Each buyer is a card: its bot pinned to a peer id, how it is talked to, and the{" "}
          <strong className="text-ink">markers</strong> that turn its replies into verdicts —
          “Congrats … Add 1$” is sold, “Freeze … No Add” is rejected. Test a marker against
          every stored reply before saving; the tester says how many would newly count as a sale.
        </p>
        <p className="mt-2">
          Two switches decide whether a buyer sells live:{" "}
          <strong className="text-ink">live runs</strong> and{" "}
          <strong className="text-ink">automatic settlement</strong>. Saving or retiring a marker
          turns live runs off again, until you have read what the buyer answers and turned them
          back on.
        </p>
      </>
    ),
  },
  {
    route: "/settings?tab=site",
    target: "settings-safety",
    placement: "bottom",
    title: "Before you go live",
    body: (
      <>
        <p>
          <strong className="text-ink">Safe mode</strong> is on, and stays on: nothing can sign
          an account out except a sale you confirmed — a hand-sale, or a live run started with
          the tick that names the buyer and the count — and only that account, while it sells.
          Nothing to switch.
        </p>
        <p className="mt-2">
          The checklist on the Dashboard tracks the six steps to selling live. Everything the
          app does is in the Activity log, with the before and after.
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
          This tour, the getting-started checklist, how a sale works, the keyboard shortcuts and
          the API reference all live under <strong className="text-ink">Help</strong>.
        </p>
        <p className="mt-2">
          <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">K</kbd> jumps to any screen or
          finds a number. That's the tour — go and connect your accounts.
        </p>
      </>
    ),
  },
];
