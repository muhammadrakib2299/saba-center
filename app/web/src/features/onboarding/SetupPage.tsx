/**
 * Set up Saba Center — the two connections everything else stands on (A4).
 *
 * The operator, 2026-11-12: after signing in, *"our system guide and setup whats need before
 * imports or something else … First user connect telegram account, then proxy account. After
 * setup both then user click for imports or go others pages — without set-up uset can't do
 * anything."*
 *
 * So until a Telegram account and the proxy account are connected, this page is the app: every
 * other page sends you here (`setupGate.ts`), and the rail shows them shut. Three steps, in the
 * order the work needs them — the account the app sells from, then the account every imported
 * number dials Telegram through, then the first import. Each connect step opens the same modal
 * *Connects* opens, so there is one way to connect either, not two that drift. The facts are
 * the Dashboard checklist's (`GET /onboarding`), read from the tables, never ticked by hand.
 */

import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Page, PageBody, PageHeader, Pill, SkeletonText, cx } from "../../components/ui";
import { useCan } from "../account/session";
import { ConnectAccountModal } from "../profile/ConnectAccount";
import { ConnectProviderModal } from "../profile/ProxyModals";
import { useOnboarding } from "./GettingStarted";
import { setupState } from "./setupGate";

export function SetupPage() {
  const onboarding = useOnboarding();
  const state = setupState(onboarding.data);
  const { can } = useCan();
  const navigate = useNavigate();
  const [connecting, setConnecting] = useState<"telegram" | "proxy" | null>(null);
  const provider = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });

  const closed = () => {
    setConnecting(null);
    void onboarding.refetch();
  };

  return (
    <Page>
      <PageHeader title="Set up Saba Center" />
      <PageBody className="scroll-area">
        <div className="mx-auto flex w-full max-w-[720px] flex-col gap-4 py-2">
          <p className="text-base leading-relaxed text-muted">
            {state?.done
              ? "Both are connected — the app is open. Import the account files next."
              : "Two connections before anything else: the Telegram account the app sells from, and the proxy account every imported account dials Telegram through. The rest of the app opens when both are in."}
          </p>

          {!state ? (
            <SkeletonText lines={6} />
          ) : (
            <ol className="flex flex-col gap-3">
              <SetupStep
                number={1}
                icon={<Icon.Phone {...ICON} />}
                title="Connect your Telegram account"
                what="The app reads the buyers' prices and sends offers through it. The buyer bots must be in its chats."
                done={state.telegram}
                doneText="Connected"
                action={
                  <Button
                    variant="primary"
                    disabled={!can("sellers.manage")}
                    onClick={() => setConnecting("telegram")}
                  >
                    Connect a Telegram account
                  </Button>
                }
                note={can("sellers.manage") ? null : "An owner connects it — you may not."}
              />
              <SetupStep
                number={2}
                icon={<Icon.Globe {...ICON} />}
                title="Connect the proxy account"
                what="kookeey or NodeMaven. Every imported account dials Telegram through an exit built from it — without it nothing can be verified or sold."
                done={state.proxy}
                doneText="Connected"
                waiting={!state.telegram}
                waitingText="After your Telegram account"
                action={
                  <Button
                    variant="primary"
                    disabled={!can("settings.manage")}
                    onClick={() => setConnecting("proxy")}
                  >
                    Connect the proxy account
                  </Button>
                }
                note={can("settings.manage") ? null : "An owner connects it — you may not."}
              />
              <SetupStep
                number={3}
                icon={<Icon.Imports {...ICON} />}
                title="Import your accounts"
                what="A folder of .session and .json pairs. The preview checks it for duplicates first; nothing is moved until you say."
                done={false}
                waiting={!state.done}
                waitingText="When both are connected"
                action={
                  <div className="flex flex-wrap gap-2">
                    <Button variant="primary" onClick={() => navigate("/imports")}>
                      Import accounts
                    </Button>
                    <Button onClick={() => navigate("/dashboard")}>Open the dashboard</Button>
                  </div>
                }
              />
            </ol>
          )}
        </div>
      </PageBody>

      {connecting === "telegram" && <ConnectAccountModal onClose={closed} />}
      {connecting === "proxy" && (
        <ConnectProviderModal provider={provider.data} initialVendor="kookeey" onClose={closed} />
      )}
    </Page>
  );
}

function SetupStep({
  number,
  icon,
  title,
  what,
  done,
  doneText,
  waiting = false,
  waitingText,
  action,
  note,
}: {
  number: number;
  icon: ReactNode;
  title: string;
  what: string;
  done: boolean;
  doneText?: string;
  /** Not yet: an earlier step comes first. */
  waiting?: boolean;
  waitingText?: string;
  action: ReactNode;
  note?: string | null;
}) {
  return (
    <li
      className={cx(
        "flex gap-3 rounded-panel border px-4 py-3",
        done ? "border-line" : waiting ? "border-line opacity-70" : "border-accent",
      )}
      aria-current={!done && !waiting ? "step" : undefined}
    >
      <span
        className={cx(
          "mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full font-mono text-sm",
          done ? "bg-good-soft text-good" : "bg-sunken text-muted",
        )}
        aria-hidden="true"
      >
        {done ? <Icon.Ok {...ICON} /> : number}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="shrink-0 text-muted [&_svg]:size-4">{icon}</span>
          <h2 className="text-md font-semibold text-ink">{title}</h2>
          {done && doneText && <Pill value={doneText} kind="plain" tone="good" dot />}
        </div>
        <p className="mt-1 text-sm leading-relaxed text-muted">{what}</p>
        {!done && (
          <div className="mt-3">
            {waiting ? <p className="text-sm text-faint">{waitingText}</p> : action}
            {!waiting && note && <p className="mt-2 text-sm text-faint">{note}</p>}
          </div>
        )}
      </div>
    </li>
  );
}
