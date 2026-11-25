/**
 * The getting-started checklist.
 *
 * Six steps from an empty app to selling live, each read from the tables — or, for the proxy
 * account, from where its identity lives — rather than ticked by hand, so the list cannot lie.
 * It sits on the Dashboard until every step is done, can be hidden, and comes back from the
 * Help menu.
 *
 * The proxy account is the second step since 2026-10-08 (todo.md §9): the operator asked for
 * the first run to tell a person to connect it the way it tells them to connect their Telegram
 * account, and the import after it cannot verify anything without it.
 */

import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api, type Onboarding, type OnboardingStep } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Panel, Progress, cx } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

const HIDE_KEY = "tgsell.checklist.hidden";

export function checklistHidden(): boolean {
  try {
    return localStorage.getItem(HIDE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setChecklistHidden(hidden: boolean) {
  try {
    if (hidden) localStorage.setItem(HIDE_KEY, "1");
    else localStorage.removeItem(HIDE_KEY);
  } catch {
    // ignore
  }
}

export function useOnboarding() {
  return useQuery({ queryKey: ["onboarding"], queryFn: api.onboarding, refetchInterval: 30_000 });
}

type StepCopy = {
  title: string;
  what: string;
  action: string;
  detail: (step: OnboardingStep) => ReactNode;
};

const PROXY_NAME = { kookeey: "kookeey", nodemaven: "NodeMaven" } as const;

/** The proxy step's line: which accounts are in, by name. Kookeey's identity can also come from
 *  the process environment, and then the line says it is not the app's. */
function proxyLine(step: OnboardingStep): string {
  const names = (step.providers ?? []).map((key) =>
    key === "kookeey" && step.source === "env" ? "kookeey (outside the app)" : (PROXY_NAME[key] ?? key),
  );
  return names.length ? `${names.join(" and ")} connected` : "Connected";
}

const COPY: Record<OnboardingStep["key"], StepCopy> = {
  seller: {
    title: "Connect your own Telegram account",
    what: "The app reads prices and sends offers through it. The buyer bots must be in its chats.",
    action: "Connect",
    detail: (step) =>
      step.done ? `${step.count} connected` : "No account connected yet",
  },
  proxy: {
    title: "Connect the proxy account",
    what: "kookeey or NodeMaven. Every imported account dials Telegram through an exit built from the one its file names — without either, nothing can be verified or sold.",
    action: "Connect",
    detail: (step) => (step.done ? proxyLine(step) : "No proxy account connected yet"),
  },
  import: {
    title: "Import the account files",
    what: "A folder of .session + .json pairs. Preview scans for duplicates first; nothing is moved.",
    action: "Import",
    detail: (step) => (step.done ? `${step.count} accounts held` : "Nothing imported yet"),
  },
  verify: {
    title: "Let the health scan prove they sign in",
    what: "Runs after every import. Only a proved sign-in makes an account sellable.",
    action: "Open inventory",
    detail: (step) =>
      step.done
        ? `${step.count} sellable${step.pending ? ` · ${step.pending} still to check` : ""}`
        : step.pending
          ? `${step.pending} waiting to be checked`
          : "Nothing to check yet",
  },
  prices: {
    title: "Pull the buyers' prices",
    what: "Hourly through your account, or Refresh now. Prices route each country to the best payer.",
    action: "Prices",
    detail: (step) =>
      step.done
        ? `${step.count} countries priced${
            step.age_seconds !== null && step.age_seconds !== undefined
              ? ` · ${Math.round(step.age_seconds / 60)} min ago`
              : ""
          }`
        : "No price list yet",
  },
  live: {
    title: "Let a buyer sell live",
    what: "On Buyers: the buyer's live switch and its auto-settle switch, both on. Safe mode stays on; each live run opens the door for its own accounts only.",
    action: "Buyers",
    // Done means a buyer *can* sell live (both switches on), so the count of runs is what is
    // left to say — "allowed" behind `done` could never be reached, and said nothing new.
    detail: (step) =>
      step.done
        ? `${step.live_buyers} buyer${step.live_buyers === 1 ? "" : "s"} can sell live${
            step.count ? ` · ${step.count} live run${step.count === 1 ? "" : "s"} completed` : " — sell from Inventory"
          }`
        : "No buyer can sell live yet",
  },
};

export function GettingStarted({
  data,
  onHide,
}: {
  data: Onboarding;
  onHide?: () => void;
  compact?: boolean;
}) {
  const navigate = useNavigate();
  const done = data.steps.filter((step) => step.done).length;
  const next = data.steps.find((step) => !step.done);

  return (
    <Panel
      title="Getting started"
      icon={<Icon.Rocket size={13} {...ICON} />}
      meta={`${done} of ${data.steps.length} done`}
      tourId="getting-started"
      actions={
        onHide && (
          <Button size="sm" variant="ghost" onClick={onHide} title="Hide until you need it again">
            <Icon.EyeOff size={11} {...ICON} />
            Hide
          </Button>
        )
      }
      bodyClassName="p-0"
      footer={
        data.complete
          ? "Every step is done"
          : next
            ? `Next: ${COPY[next.key].title.toLowerCase()}`
            : undefined
      }
    >
      <div className="px-3 pt-3">
        <Progress value={done} max={data.steps.length} tone={data.complete ? "good" : "accent"} />
      </div>
      <ol className="px-1 pb-1 pt-2">
        {data.steps.map((step, index) => {
          const copy = COPY[step.key];
          const isNext = next?.key === step.key;
          return (
            <li
              key={step.key}
              className={cx("flex h-10 items-center gap-3 rounded-control px-2", isNext && "bg-accent-soft")}
            >
              <span
                className={cx(
                  "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full font-mono text-xs font-semibold",
                  step.done
                    ? "bg-good text-good-ink"
                    : isNext
                      ? "bg-accent text-accent-ink"
                      : "border border-line-strong bg-surface text-muted",
                )}
              >
                {step.done ? <Icon.Check size={12} {...ICON} /> : index + 1}
              </span>
              <Tooltip tip={copy.what}>
                <span className={cx("min-w-0 truncate text-base font-medium", step.done ? "text-muted" : "text-ink")}>
                  {copy.title}
                </span>
              </Tooltip>
              <span className={cx("ml-auto min-w-0 truncate text-xs", step.done ? "text-good" : "text-faint")}>
                {copy.detail(step)}
              </span>
              {!step.done && (
                <Button
                  size="sm"
                  variant={isNext ? "primary" : "secondary"}
                  className="shrink-0"
                  onClick={() => navigate(step.to)}
                >
                  {copy.action}
                </Button>
              )}
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
