/**
 * Help, in the topbar: the tour, the checklist, how a sale works, the shortcuts, the API.
 *
 * A new operator's questions are always the same four — what is this, what do I do first,
 * how does a sale actually happen, and is there a faster way. Each has one entry here, and a
 * program's question — what can I call — has the fifth.
 *
 * Brought up to the project on 2026-10-08 (todo.md §10): the walkthrough starts with the two
 * accounts to connect and says the tick, the two switches and the four buyers as they are; the
 * shortcuts list every `g` jump the rail really has (it offered `g s`, which went nowhere, and
 * left out three); and the checklist entry opens the checklist even when it is complete or
 * the Dashboard is already open — both of which it silently failed to do.
 */

import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { tourDone, useTour } from "../../components/tour";
import {
  Button,
  Callout,
  Dropdown,
  Kbd,
  MenuDivider,
  MenuItem,
  MenuLabel,
  Modal,
  Steps,
} from "../../components/ui";
import { MAIN_TOUR } from "./tourSteps";
import { Tooltip } from "../../components/tooltip";

const WELCOME_KEY = "tgsell.welcome.seen";

export function HelpMenu() {
  const tour = useTour();
  const navigate = useNavigate();
  const [how, setHow] = useState(false);
  const [keys, setKeys] = useState(false);

  return (
    <>
      <Dropdown
        width={270}
        trigger={({ open, toggle }) => (
          <Tooltip tip="Help" describes={false}>
            <button
              type="button"
              onClick={toggle}
              data-tour="help-menu"
              aria-label="Help"
              className={
                "press inline-flex h-[30px] items-center gap-1.5 rounded-[6px] px-2 text-sm font-medium " +
                (open ? "bg-accent-soft text-accent" : "text-muted hover:bg-sunken hover:text-ink")
              }
            >
              <Icon.Help size={15} {...ICON} />
              Help
            </button>
          </Tooltip>
        )}
      >
        {(close) => (
          <div className="py-1">
            <MenuLabel>Learn</MenuLabel>
            <MenuItem
              icon={<Icon.Tour size={14} {...ICON} />}
              onClick={() => {
                close();
                tour.start(MAIN_TOUR, "main");
              }}
              right={!tourDone("main") ? <span className="text-accent">new</span> : undefined}
            >
              Take the tour
            </MenuItem>
            <MenuItem
              icon={<Icon.ListChecks size={14} {...ICON} />}
              onClick={() => {
                close();
                // The Dashboard reads `?checklist=1`: it un-hides the panel and draws it even
                // when every step is done. Hiding was a stored flag the Dashboard read only
                // when it mounted, so from the Dashboard itself this entry did nothing — and a
                // finished checklist was never drawn at all, whatever its footer promised.
                navigate("/dashboard?checklist=1");
              }}
            >
              Getting-started checklist
            </MenuItem>
            <MenuItem
              icon={<Icon.Guide size={14} {...ICON} />}
              onClick={() => {
                close();
                setHow(true);
              }}
            >
              How a sale works
            </MenuItem>
            <MenuDivider />
            <MenuLabel>Faster</MenuLabel>
            <MenuItem
              icon={<Icon.Keyboard size={14} {...ICON} />}
              onClick={() => {
                close();
                setKeys(true);
              }}
              right={<Kbd>?</Kbd>}
            >
              Keyboard shortcuts
            </MenuItem>
            <MenuItem
              icon={<Icon.OpenExternal size={14} {...ICON} />}
              onClick={() => {
                close();
                window.open("/api/docs", "_blank");
              }}
            >
              API reference
            </MenuItem>
          </div>
        )}
      </Dropdown>

      {how && <HowItWorks onClose={() => setHow(false)} />}
      {keys && <Shortcuts onClose={() => setKeys(false)} />}
    </>
  );
}

/* ================================================================ how it works */

export function HowItWorks({ onClose }: { onClose: () => void }) {
  const tour = useTour();
  return (
    <Modal
      width="lg"
      title="How a sale works"
      subtitle="From a folder of files to money in a buyer's balance — and the one step that cannot be undone."
      icon={<Icon.Guide size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Close</Button>
          <Button
            variant="primary"
            onClick={() => {
              onClose();
              tour.start(MAIN_TOUR, "main");
            }}
          >
            <Icon.Tour size={12} {...ICON} />
            Show me on the screens
          </Button>
        </>
      }
    >
      <Steps
        steps={[
          {
            title: "Connect — your Telegram account and the proxy account",
            body: (
              <>
                Prices are read and every offer is sent through your own Telegram account
                (<em>Connects → Telegram Accounts</em>). Every imported account dials Telegram
                through a kookeey exit built from the proxy account (<em>Connects → Proxy</em>).
                Without both, nothing below can happen.
              </>
            ),
          },
          {
            title: "Import — files become inventory",
            body: (
              <>
                Each account is a pair: a <code className="font-mono text-xs">.session</code>{" "}
                (the credential) and a <code className="font-mono text-xs">.json</code> sidecar
                (phone, device, proxy). The importer copies them into the vault, names numbers
                already held as duplicates before copying anything, holds half-pairs until the
                other half arrives, and reads the country from the number itself.
              </>
            ),
          },
          {
            title: "Verify — prove each one still signs in",
            body: (
              <>
                After every import the app dials each new account through its own exit and asks
                Telegram who it is. Alive → <strong className="text-ink">Active Stock</strong>.
                A cloud password nobody handed over → <strong className="text-ink">2FA Waiting</strong>.
                Dead or banned → set aside under that fate, with Telegram's own reason.
                Unreachable → left as it was and tried again by the app, because a proxy outage
                is not death.
              </>
            ),
          },
          {
            title: "Prices — know what every buyer pays",
            body: (
              <>
                Each buyer publishes a country price list — <code className="font-mono text-xs">/list</code>,{" "}
                <code className="font-mono text-xs">/cap</code>, NewOne's own app — and most a
                channel. Channels are read every minute and bots asked every hour, through your
                account, into one matrix. The best payer per country is what routing uses; the
                recorded sale price always comes from the buyer's own confirmation.
              </>
            ),
          },
          {
            title: "Offer — the buyer signs in as the account",
            body: (
              <>
                Your account hands the number over — TG-Lion takes{" "}
                <code className="font-mono text-xs">/sell</code> and then the number, TG GET and
                BOT - STAR the number alone, and NewOne is driven through its own mini app. The
                buyer starts signing in, Telegram sends a login code <em>to the account being
                sold</em>, and the app reads it from that account's own service chat and hands it
                over.
              </>
            ),
          },
          {
            title: "Verdict — the reply is classified, never guessed",
            body: (
              <>
                “Account received … Price ( 0.65 )” is a quote; “verified and 0.65$ added” is a
                sale; “Freeze … No Add” is a rejection. Markers you can test decide which. A reply
                that matches nothing is <strong className="text-ink">unknown</strong>, changes
                nothing, and waits for you to read it.
              </>
            ),
          },
          {
            title: "Settle — the one-way door",
            body: (
              <>
                Only a confirmed sale goes through it — a hand-sale, or a live run for an account
                that run was confirmed for, to a buyer allowed to settle automatically: write the
                sale in cents, archive the pair with hashes, then sign our own device out. That
                sign-out deletes our credential, and it is what every buyer here waits for before
                paying (“you have an active session you haven't logged out from”). Nobody else's
                device is touched.
              </>
            ),
          },
        ]}
      />

      <div className="mt-4 space-y-2">
        <p className="text-sm font-semibold uppercase tracking-[0.06em] text-faint">
          Before the first live run
        </p>
        <Callout tone="warn" compact>
          <strong>Two switches per buyer, on Buyers.</strong> Live runs, and automatic settlement —
          both stay off until you turn them on, and any marker change turns live runs off again.
          Read what a buyer answers before you trust it with a run.
        </Callout>
        <Callout tone="info" compact>
          <strong>Safe mode stays on.</strong> No code path can sign an account out except a sale you
          confirmed — a hand-sale, or a live run started with the tick that names the buyer and the
          count — and only for those accounts, one at a time, for as long as each takes.
        </Callout>
        <Callout tone="neutral" compact>
          <strong>Selling by hand works the same way.</strong> <em>Sell by hand</em> on the row
          opens a drawer: copy the number, get the login code, record the sale, and — when the buyer
          needs it — sign out through the same protected door.
        </Callout>
      </div>
    </Modal>
  );
}

/* ================================================================== shortcuts */

/** Every key here is one the app listens for — `App.tsx` (the rail's `key`s, `?`, Ctrl+B,
 *  Ctrl+Shift+L), `command.tsx` (Ctrl+K, `/`), `table.tsx` (j/k/↑/↓, ↵, Esc) and the sell
 *  dialog (D90). The `g` rows are the rail's own letters; Users answers only for someone the
 *  rail shows it to. */
const SHORTCUTS: { keys: string[]; what: string }[] = [
  { keys: ["Ctrl", "K"], what: "Command palette — go anywhere, find a number" },
  { keys: ["/"], what: "Focus the search box on the current screen" },
  { keys: ["Ctrl", "B"], what: "Collapse or expand the sidebar" },
  { keys: ["Ctrl", "Shift", "L"], what: "Lock the screen — your PIN takes it back" },
  { keys: ["j", "k"], what: "Move down / up the table (↓ ↑ as well)" },
  { keys: ["↵"], what: "Open the highlighted row" },
  { keys: ["Esc"], what: "Close a dialog, drawer or menu" },
  { keys: ["Space", "↵"], what: "In the sell dialog: tick the confirmation, then start" },
  { keys: ["?"], what: "This list" },
  { keys: ["g", "then d i p m b"], what: "Go to Dashboard, Inventory, Prices, Sales, Buyers" },
  { keys: ["g", "then t u o , a"], what: "Go to Imports, Connects, Users, Settings, Audits & Logs" },
];

export function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <Modal
      width="sm"
      title="Keyboard shortcuts"
      icon={<Icon.Keyboard size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <ul className="divide-y divide-line">
        {SHORTCUTS.map((row) => (
          <li key={row.what} className="flex items-center justify-between gap-4 py-2 text-base">
            <span className="text-ink">{row.what}</span>
            <span className="flex shrink-0 items-center gap-1">
              {row.keys.map((key) => (
                <Kbd key={key}>{key}</Kbd>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </Modal>
  );
}

/* ==================================================================== welcome */

/** Shown once, the first time the app is opened unlocked. */
export function WelcomeDialog() {
  const tour = useTour();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    try {
      if (!localStorage.getItem(WELCOME_KEY) && !tourDone("main")) setOpen(true);
    } catch {
      // ignore
    }
  }, []);

  const dismiss = () => {
    try {
      localStorage.setItem(WELCOME_KEY, "1");
    } catch {
      // ignore
    }
    setOpen(false);
  };

  if (!open) return null;

  return (
    <Modal
      width="md"
      title="Welcome — here is the shape of it"
      subtitle="Two minutes now saves the first hour."
      icon={<Icon.Sparkles size={16} {...ICON} />}
      onClose={dismiss}
      footer={
        <>
          <Button onClick={dismiss}>I'll explore myself</Button>
          <Button
            variant="primary"
            onClick={() => {
              dismiss();
              tour.start(MAIN_TOUR, "main");
            }}
          >
            <Icon.Tour size={12} {...ICON} />
            Show me around
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <WelcomeRow
          icon={<Icon.Phone size={15} {...ICON} />}
          title="First, connect two accounts"
          body="On Connects, in the rail: your own Telegram account — prices and offers go through it — and the proxy account, which every imported account's exit is built from. Nothing sells until both are connected."
        />
        <WelcomeRow
          icon={<Icon.Imports size={15} {...ICON} />}
          title="Import a folder, get an inventory"
          body="Every .session + .json pair becomes an account with a country, a state and a health check. Duplicates are found before anything is copied."
        />
        <WelcomeRow
          icon={<Icon.Prices size={15} {...ICON} />}
          title="See what every buyer pays, per country"
          body="Read through your own Telegram account — the buyers' channels every minute, their bots every hour. Each account is routed to the buyer that pays most."
        />
        <WelcomeRow
          icon={<Icon.Sell size={15} {...ICON} />}
          title="Sell live when you say so"
          body="Tick the rows, press Sell, and tick the box that names the buyer and the count. A live run signs sold accounts out — which is what makes buyers pay — and only for a buyer you have allowed to sell live, on Buyers."
        />
        <WelcomeRow
          icon={<Icon.SellByHand size={15} {...ICON} />}
          title="Or sell one by hand"
          body="Copy a number, paste it to the buyer, read the login code the app fetches for you, record the sale."
        />
      </div>
      <p className="mt-4 text-sm text-muted">
        The Dashboard keeps a six-step checklist until everything is in place to sell live. Help,
        top right, has this tour and more.
      </p>
    </Modal>
  );
}

function WelcomeRow({
  icon,
  title,
  body,
}: {
  icon: React.ReactNode;
  title: string;
  body: string;
}) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-px flex h-8 w-8 shrink-0 items-center justify-center rounded-[7px] bg-accent-soft text-accent">
        {icon}
      </span>
      <div>
        <p className="text-base font-semibold text-ink">{title}</p>
        <p className="mt-0.5 text-sm leading-relaxed text-muted">{body}</p>
      </div>
    </div>
  );
}
