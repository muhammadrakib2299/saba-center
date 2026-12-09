/**
 * The second half of the first-run journey (journey.ts): Telegram → Proxy → Ready.
 *
 * The operator, 2026-11-12: *"First user connect telegram account, then proxy account. After
 * setup both then user click for imports or go others pages — without set-up user can't do
 * anything"* (A4). And 2026-11-13: show the whole workflow, cleanly — icons for actions, short
 * lines, no gradients.
 *
 * So until both connections have been in once on this installation (D243), the shell does not
 * draw at all: this journey stands in the same frame as sign-in and the PIN, one step on the
 * card at a time. It used to be a page inside the app with a padlocked rail beside it — a whole
 * app on screen that could not be used. Each connect step opens the same modal *Connects* opens,
 * so there is one way to connect either, not two that drift. The facts are the Dashboard
 * checklist's (`GET /onboarding`), read from the tables, never ticked by hand.
 *
 * *My account* stays in reach (D114): an icon in the top bar opens it in a drawer, for the PIN,
 * the sessions and the password — the one way to them for a person held on a step.
 *
 * *Ready* is drawn once, at the moment both connections land, and hands the person into the
 * app — to the import, or to the dashboard.
 */

import { Suspense, lazy, useState } from "react";
import { Navigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DrawCheck, MarkLoader } from "../../components/motion";
import { Button, Callout, ChoiceCards, Drawer, IconButton, Steps, problemOf } from "../../components/ui";
import { CardChip, ChipRow } from "../../components/connectionCard";
import { useCan } from "../account/session";
import { ConnectAccountModal, FirstSyncLine } from "../profile/ConnectAccount";
import { FromCenter } from "../profile/FromCenter";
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

/* Its own chunk, as in the shell: fetched when the drawer first opens, not with the journey. */
const AccountPage = lazy(async () => ({ default: (await import("../account/AccountPage")).AccountPage }));

/** *My account* from the journey. D114 kept it open while setting up; since the journey stands
 *  in place of the shell (D118), its top bar offered Help and Sign out only, and a person held on
 *  a step — a member shown *An owner connects this* — had no way to their PIN or sessions. */
function JourneyAccount() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <IconButton label="My account" onClick={() => setOpen(true)}>
        <Icon.Account {...ICON} />
      </IconButton>
      {open && (
        <Drawer
          title="My account"
          icon={<Icon.Account {...ICON} />}
          width="lg"
          bodyClassName="flex flex-col p-0"
          onClose={() => setOpen(false)}
        >
          <Suspense
            fallback={
              <div className="flex flex-1 items-center justify-center p-6">
                <MarkLoader size={28} />
              </div>
            }
          >
            <AccountPage titled={false} />
          </Suspense>
        </Drawer>
      )}
    </>
  );
}

/**
 * The answer to *is the setup finished?* did not come. Drawing the shell on a failed read opened
 * every page, unguarded, until a later poll answered (the setup review's S11). On a PC the app
 * waits for an answer instead, in the journey's frame, and says why; the poll goes on asking by
 * itself, and *Try again* asks now.
 */
export function SetupNotKnown({
  error,
  asking,
  onRetry,
}: {
  error: unknown;
  asking: boolean;
  onRetry: () => void;
}) {
  return (
    <JourneyFrame
      step="telegram"
      view="not-known"
      width="wide"
      title="Setup not checked"
      lead={problemOf(error)?.detail ?? "The app did not answer. It may still be starting."}
      actions={<JourneySignOut />}
    >
      <Button variant="primary" size="lg" bar disabled={asking} onClick={onRetry}>
        {asking ? "Asking…" : "Try again"}
        <Icon.Refresh size={16} {...ICON} className={asking ? "animate-spin" : undefined} />
      </Button>
    </JourneyFrame>
  );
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
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const step = setupStep(state);

  const closed = () => {
    setConnecting(null);
    void onboarding.refetch();
  };

  const signOut = <JourneySignOut />;
  const account = <JourneyAccount />;
  // The first sync goes on after its dialog is closed, and the journey moves to the next step:
  // a line there opens it again while it runs, and for a day after if it did not go through
  // (the setup review's S4).
  const firstSyncs = (sellers.data ?? [])
    .filter((seller) => seller.authorized)
    .map((seller) => (
      <FirstSyncLine key={seller.phone} phone={seller.phone} name={seller.label || seller.phone_masked} className="mt-4" />
    ));

  return (
    <>
      {step === "telegram" && (
        <JourneyFrame
          step="telegram"
          width="wide"
          title="Connect Telegram"
          lead="The account the app sells from"
          actions={
            <>
              <JourneyHelp tip="Prices are read and offers are sent through it. The buyer bots must be in its chats." />
              {account}
              {signOut}
            </>
          }
        >
          {/* D259: what this member connected on center comes here by itself. */}
          <FromCenter className="mb-5" />
          <p className="text-xs font-medium text-muted">You'll need</p>
          <ChipRow flush className="mt-2">
            <CardChip icon={<Icon.Phone {...ICON} />}>Phone number</CardChip>
            <CardChip icon={<Icon.Otp {...ICON} />}>Login code</CardChip>
            <CardChip icon={<Icon.Password {...ICON} />}>Cloud password, if set</CardChip>
          </ChipRow>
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
          width="wide"
          title="Connect proxy"
          lead="Every account reaches Telegram through it"
          actions={
            <>
              <JourneyHelp tip="Each imported account gets its own exit from this proxy account. Without it nothing can be verified or sold." />
              {account}
              {signOut}
            </>
          }
        >
          <FromCenter className="mb-5" />
          <ChoiceCards
            ariaLabel="Proxy provider"
            options={VENDORS.map((option) => ({ value: option.key, label: option.name, hint: option.what }))}
            value={vendor}
            onChange={setVendor}
          />
          <div className="mt-5">
            <ConnectStep
              permitted={can("settings.manage")}
              onConnect={() => setConnecting("proxy")}
              label={`Connect ${VENDORS.find((option) => option.key === vendor)?.name}`}
            />
          </div>
          {firstSyncs}
        </JourneyFrame>
      )}

      {step === "ready" && (
        <JourneyFrame
          step="ready"
          width="wide"
          title="You're ready"
          lead="Both connections are in"
          actions={signOut}
        >
          <div className="flex items-center gap-5">
            <DrawCheck size={56} />
            <div className="stagger min-w-0 flex-1">
              <Steps
                steps={[
                  { title: "Telegram connected", done: true },
                  { title: "Proxy connected", done: true },
                ]}
              />
            </div>
          </div>
          <div className="mt-6 flex items-center gap-2">
            <Button variant="primary" size="lg" bar className="flex-1" onClick={() => onFinish("/imports")}>
              Import accounts
              <Icon.ArrowRight size={16} {...ICON} />
            </Button>
            <IconButton label="Open the dashboard" className="h-10 w-10" onClick={() => onFinish("/dashboard")}>
              <Icon.Dashboard {...ICON} />
            </IconButton>
          </div>
          {firstSyncs}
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
    <Button variant="primary" size="lg" bar onClick={onConnect}>
      {label}
      <Icon.ArrowRight size={16} {...ICON} />
    </Button>
  );
}
