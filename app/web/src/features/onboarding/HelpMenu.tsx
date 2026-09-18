/**
 * Help, in the topbar: the tour, the checklist, how a sale works, the shortcuts.
 *
 * A new operator's questions are always the same four — what is this, what do I do first,
 * how does a sale actually happen, and is there a faster way. Each has one entry here.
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
import { setChecklistHidden } from "./GettingStarted";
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
                setChecklistHidden(false);
                navigate("/dashboard");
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
            title: "Import — files become inventory",
            body: (
              <>
                Each account is a pair: a <code className="font-mono text-xs">.session</code>{" "}
                (the credential) and a <code className="font-mono text-xs">.json</code> sidecar
                (phone, device, proxy). The importer copies them into the vault, skips numbers
                already held, quarantines half-pairs, and reads the country from the number itself.
              </>
            ),
          },
          {
            title: "Verify — prove each one still signs in",
            body: (
              <>
                After every import the app dials each new account through its own proxy exit and
                asks Telegram who it is. Alive → <strong className="text-ink">sellable</strong>.
                Dead or banned → quarantined. Cloud password set → locked. Unreachable → left as it
                was, because a proxy outage is not death.
              </>
            ),
          },
          {
            title: "Prices — know what every buyer pays",
            body: (
              <>
                Each buyer publishes a country price list (<code className="font-mono text-xs">/list</code>,{" "}
                <code className="font-mono text-xs">/cap</code>, a channel). Read hourly through
                your account, into one matrix. The best payer per country is what routing uses;
                the recorded sale price always comes from the buyer's own confirmation.
              </>
            ),
          },
          {
            title: "Offer — the buyer signs in as the account",
            body: (
              <>
                Your account sends the number to the buyer bot (TG GET: just the number; TG-Lion:
                the <em>Sell Account</em> button, then the number). The buyer starts signing in,
                Telegram sends a login code <em>to the account being sold</em>, the app reads it
                from that account's own service chat and hands it to the buyer.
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
                Only a confirmed sale goes through it, only in a live run, only for an account the run
                was confirmed for: write the sale in cents, archive the pair with hashes, then sign
                the account out.
                The sign-out deletes the credential — and for TG GET it is what releases the
                payment (“you have an active session you haven't logged out from”).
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
          <strong>Dry-run every buyer first and read every transcript.</strong> Live runs stay off
          for a buyer until that has happened, and any marker change turns them off again.
        </Callout>
        <Callout tone="info" compact>
          <strong>Safe mode stays on.</strong> No code path can sign an account out except a sale you
          confirmed — a hand-sale, or a live run whose buyer name you typed — and only for those
          accounts, one at a time, for as long as each takes.
        </Callout>
        <Callout tone="neutral" compact>
          <strong>Selling by hand works the same way.</strong> Copy the number from Inventory, get
          the login code from the row's actions, record the sale, and — if the buyer needs it —
          sign out through the same protected door.
        </Callout>
      </div>
    </Modal>
  );
}

/* ================================================================== shortcuts */

const SHORTCUTS: { keys: string[]; what: string }[] = [
  { keys: ["Ctrl", "K"], what: "Command palette — go anywhere, find a number" },
  { keys: ["/"], what: "Focus the search box on the current screen" },
  { keys: ["Ctrl", "B"], what: "Collapse or expand the sidebar" },
  { keys: ["Ctrl", "Shift", "L"], what: "Lock the screen — your PIN takes it back" },
  { keys: ["j", "k"], what: "Move down / up the table" },
  { keys: ["↵"], what: "Open the highlighted row" },
  { keys: ["Esc"], what: "Close a dialog, drawer or menu" },
  { keys: ["?"], what: "This list" },
  { keys: ["g", "then i"], what: "Go to Inventory (also g d, g s, g p, g b, g m, g t)" },
  { keys: ["g", "then o"], what: "Go to Users" },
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
          icon={<Icon.Imports size={15} {...ICON} />}
          title="Import a folder, get an inventory"
          body="Every .session + .json pair becomes an account with a country, a state and a health check. Duplicates are found before anything is copied."
        />
        <WelcomeRow
          icon={<Icon.Prices size={15} {...ICON} />}
          title="See what every buyer pays, per country"
          body="Prices are read hourly through your own Telegram account. Each account is routed to the buyer that pays most."
        />
        <WelcomeRow
          icon={<Icon.Sell size={15} {...ICON} />}
          title="Sell in a dry run first, live when you say so"
          body="A dry run talks to the buyer and signs nothing out. A live run signs sold accounts out — which is what makes buyers pay — only after live runs are switched on for that buyer and you type its name."
        />
        <WelcomeRow
          icon={<Icon.SellByHand size={15} {...ICON} />}
          title="Or sell one by hand"
          body="Copy a number, paste it to the buyer, read the login code the app fetches for you, record the sale."
        />
      </div>
      <p className="mt-4 text-sm text-muted">
        The Dashboard keeps a six-step checklist until the first live sale. Help, top right,
        has this tour and more.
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
