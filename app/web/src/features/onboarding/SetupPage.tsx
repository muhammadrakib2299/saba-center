/**
 * The second half of the first-run journey (journey.ts): Telegram → Proxy → Ready.
 *
 * The operator, 2026-11-12: *"First user connect telegram account, then proxy account. After
 * setup both then user click for imports or go others pages — without set-up user can't do
 * anything"* (A4). And 2026-11-13: show the whole workflow, cleanly — icons for actions, short
 * lines, no gradients.
 *
 * So until both connections are in, the shell does not draw at all: this journey stands in the
 * same frame as sign-in and the PIN, with the same five-step strip, one step on the card at a
 * time. It used to be a page inside the app with a padlocked rail beside it — a whole app on
 * screen that could not be used. Each connect step opens the same modal *Connects* opens, so
 * there is one way to connect either, not two that drift. The facts are the Dashboard
 * checklist's (`GET /onboarding`), read from the tables, never ticked by hand.
 *
 * *Ready* is drawn once, at the moment both connections land, and hands the person into the
 * app — to the import, or to the dashboard.
 */

import { useState, type ReactNode } from "react";
import { Navigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Callout, IconButton, cx } from "../../components/ui";
import { useCan } from "../account/session";
import { ConnectAccountModal } from "../profile/ConnectAccount";
import { ConnectProviderModal } from "../profile/ProxyModals";
import { useOnboarding } from "./GettingStarted";
import { JourneyFrame, JourneyHelp, JourneySignOut } from "./JourneyFrame";
import { setupStep } from "./journey";
import type { SetupState } from "./setupGate";

/** `/setup` is no longer a page: setup draws in place of the shell until it is done, and after
 *  that the address leads to the dashboard. Kept so an old link still lands somewhere. */
export function SetupPage() {
  return <Navigate to="/dashboard" replace />;
}

type Vendor = "kookeey" | "nodemaven";

const VENDORS: { key: Vendor; name: string; what: string }[] = [
  { key: "kookeey", name: "kookeey", what: "Residential, per country" },
  { key: "nodemaven", name: "NodeMaven", what: "Residential gateway" },
];

export function SetupJourney({
  state,
  onFinish,
}: {
  state: SetupState;
  /** Ready's hand-off: where the person chose to go. */
  onFinish: (to: "/imports" | "/dashboard") => void;
}) {
  const onboarding = useOnboarding();
  const { can } = useCan();
  const [connecting, setConnecting] = useState<"telegram" | "proxy" | null>(null);
  const [vendor, setVendor] = useState<Vendor>("kookeey");
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const step = setupStep(state);

  const closed = () => {
    setConnecting(null);
    void onboarding.refetch();
  };

  const signOut = <JourneySignOut />;

  return (
    <>
      {step === "telegram" && (
        <JourneyFrame
          step="telegram"
          icon={<Icon.Phone size={18} {...ICON} />}
          title="Connect Telegram"
          lead="The account the app sells from"
          actions={
            <>
              <JourneyHelp tip="Prices are read and offers are sent through it. The buyer bots must be in its chats." />
              {signOut}
            </>
          }
        >
          <NeedList
            items={[
              { icon: <Icon.Phone {...ICON} />, label: "Phone number" },
              { icon: <Icon.Otp {...ICON} />, label: "Login code" },
              { icon: <Icon.Password {...ICON} />, label: "Cloud password, if set" },
            ]}
          />
          <div className="mt-5">
            <ConnectStep
              permitted={can("sellers.manage")}
              onConnect={() => setConnecting("telegram")}
              label="Connect Telegram"
            />
          </div>
        </JourneyFrame>
      )}

      {step === "proxy" && (
        <JourneyFrame
          step="proxy"
          icon={<Icon.Globe size={18} {...ICON} />}
          title="Connect proxy"
          lead="Every account reaches Telegram through it"
          actions={
            <>
              <JourneyHelp tip="Each imported account gets its own exit from this proxy account. Without it nothing can be verified or sold." />
              {signOut}
            </>
          }
        >
          <div role="radiogroup" aria-label="Proxy provider" className="grid grid-cols-2 gap-3">
            {VENDORS.map((option) => (
              <VendorTile
                key={option.key}
                name={option.name}
                what={option.what}
                selected={vendor === option.key}
                onSelect={() => setVendor(option.key)}
              />
            ))}
          </div>
          <div className="mt-5">
            <ConnectStep
              permitted={can("settings.manage")}
              onConnect={() => setConnecting("proxy")}
              label={`Connect ${VENDORS.find((option) => option.key === vendor)?.name}`}
            />
          </div>
        </JourneyFrame>
      )}

      {step === "ready" && (
        <JourneyFrame
          step="ready"
          icon={<Icon.Ok size={18} {...ICON} />}
          title="You're ready"
          lead="Both connections are in"
          actions={signOut}
        >
          <ul className="space-y-2">
            <DoneRow icon={<Icon.Phone {...ICON} />} label="Telegram" />
            <DoneRow icon={<Icon.Globe {...ICON} />} label="Proxy" />
          </ul>
          <div className="mt-6 flex items-center gap-2">
            <Button variant="primary" size="lg" className="flex-1" onClick={() => onFinish("/imports")}>
              <Icon.Imports size={16} {...ICON} />
              Import accounts
            </Button>
            <IconButton label="Open the dashboard" className="h-10 w-10" onClick={() => onFinish("/dashboard")}>
              <Icon.Dashboard {...ICON} />
            </IconButton>
          </div>
        </JourneyFrame>
      )}

      {connecting === "telegram" && <ConnectAccountModal onClose={closed} />}
      {connecting === "proxy" && (
        <ConnectProviderModal provider={provider.data} initialVendor={vendor} onClose={closed} />
      )}
    </>
  );
}

/** The step's one action, or — for a person who may not take it — who can. */
function ConnectStep({
  permitted,
  onConnect,
  label,
}: {
  permitted: boolean;
  onConnect: () => void;
  label: string;
}) {
  if (!permitted) {
    return (
      <Callout tone="neutral" compact icon={<Icon.Lock size={14} {...ICON} />}>
        An owner connects this
      </Callout>
    );
  }
  return (
    <Button variant="primary" size="lg" className="w-full" onClick={onConnect}>
      <Icon.Link size={16} {...ICON} />
      {label}
    </Button>
  );
}

function VendorTile({
  name,
  what,
  selected,
  onSelect,
}: {
  name: string;
  what: string;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cx(
        "press motion-fast flex flex-col items-start gap-1 rounded-control border px-4 py-3 text-left",
        selected ? "border-accent bg-accent-soft" : "border-line bg-surface hover:border-line-strong",
      )}
    >
      <span className="flex w-full items-center justify-between">
        <span className="text-md font-semibold text-ink">{name}</span>
        {selected && <Icon.Ok size={16} {...ICON} className="text-accent" />}
      </span>
      <span className="text-xs text-muted">{what}</span>
    </button>
  );
}

function DoneRow({ icon, label }: { icon: ReactNode; label: string }) {
  return (
    <li className="flex items-center gap-3 rounded-control border border-line px-3 py-2.5">
      <span className="text-muted [&_svg]:size-4">{icon}</span>
      <span className="flex-1 text-md text-ink">{label}</span>
      <span className="flex items-center gap-1.5 text-sm text-good">
        <Icon.Ok size={14} {...ICON} />
        Connected
      </span>
    </li>
  );
}

/** What to have to hand before starting — so nobody walks away mid-step to find it. */
function NeedList({ items }: { items: { icon: ReactNode; label: string }[] }) {
  return (
    <div>
      <p className="text-xs font-medium text-muted">You'll need</p>
      <ul className="mt-2 flex flex-wrap gap-2">
        {items.map((item) => (
          <li
            key={item.label}
            className="flex items-center gap-1.5 rounded-control border border-line bg-sunken px-2.5 py-1.5 text-sm text-ink [&_svg]:size-3.5 [&_svg]:text-muted"
          >
            {item.icon}
            {item.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
