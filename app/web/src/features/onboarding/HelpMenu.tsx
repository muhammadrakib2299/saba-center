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
  IconButton,
  Modal,
  Steps,
} from "../../components/ui";
import { MAIN_TOUR } from "./tourSteps";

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
          <IconButton label="Help" active={open} onClick={toggle} data-tour="help-menu">
            <Icon.Help {...ICON} />
          </IconButton>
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
      subtitle="From a folder of files to money in a buyer's balance"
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
            body: <>Offers go through your Telegram account; imported accounts dial through the proxy account's exits.</>,
          },
          {
            title: "Import — files become inventory",
            body: (
              <>
                <code className="font-mono text-xs">.session</code> + <code className="font-mono text-xs">.json</code> pairs
                are copied into the vault; duplicates are named before anything is copied.
              </>
            ),
          },
          {
            title: "Verify — prove each one still signs in",
            body: (
              <>
                Alive goes to <strong className="text-ink">Active Stock</strong>, an unknown cloud password to{" "}
                <strong className="text-ink">2FA Waiting</strong>, dead or banned to its fate.
              </>
            ),
          },
          {
            title: "Prices — know what every buyer pays",
            body: <>Channels are read every minute and bots every hour; each country goes to the best payer.</>,
          },
          {
            title: "Offer — the buyer signs in as the account",
            body: <>The number goes to the buyer, and the app reads the login code from the account's own chat.</>,
          },
          {
            title: "Verdict — the reply is classified, never guessed",
            body: (
              <>
                Markers turn a reply into a quote, a sale or a rejection; a reply that matches none is{" "}
                <strong className="text-ink">unknown</strong> and changes nothing.
              </>
            ),
          },
          {
            title: "Settle — the one-way door",
            body: <>A confirmed sale is written in cents, the pair archived, then our own device signed out.</>,
          },
        ]}
      />

      <div className="mt-4 space-y-2">
        <p className="text-sm font-medium text-muted">Before the first live run</p>
        <Callout tone="warn" compact>
          <strong>Two switches per buyer, on Buyers:</strong> live runs and automatic settlement, both off until you
          turn them on.
        </Callout>
        <Callout tone="info" compact>
          <strong>Safe mode stays on:</strong> only a sale you confirmed can sign an account out.
        </Callout>
        <Callout tone="neutral" compact>
          <strong>Selling by hand works the same way:</strong> the drawer copies the number, reads the code and
          records the sale.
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
          body="Your Telegram account and the proxy account, both on Connects."
        />
        <WelcomeRow
          icon={<Icon.Imports size={15} {...ICON} />}
          title="Import a folder, get an inventory"
          body="Every .session + .json pair becomes an account with a country, a state and a health check."
        />
        <WelcomeRow
          icon={<Icon.Prices size={15} {...ICON} />}
          title="See what every buyer pays, per country"
          body="Read through your own Telegram account, per buyer and per country."
        />
        <WelcomeRow
          icon={<Icon.Sell size={15} {...ICON} />}
          title="Sell live when you say so"
          body="Tick the rows, press Sell, and tick the box that names the buyer and the count."
        />
        <WelcomeRow
          icon={<Icon.SellByHand size={15} {...ICON} />}
          title="Or sell one by hand"
          body="Copy a number, paste it to the buyer, read the login code, record the sale."
        />
      </div>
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
      <span className="mt-px flex h-8 w-8 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent">
        {icon}
      </span>
      <div>
        <p className="text-base font-semibold text-ink">{title}</p>
        <p className="mt-0.5 text-sm leading-relaxed text-muted">{body}</p>
      </div>
    </div>
  );
}
