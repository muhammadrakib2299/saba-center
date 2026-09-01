/**
 * The getting-started checklist.
 *
 * Six steps from an empty app to a live sale, each read from the tables rather than
 * ticked by hand, so the list cannot lie. It sits on the Dashboard until every step is
 * done, can be hidden, and comes back from the Help menu.
 */

import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api, type Onboarding, type OnboardingStep } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Panel, Progress, cx } from "../../components/ui";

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

const COPY: Record<OnboardingStep["key"], StepCopy> = {
  seller: {
    title: "Connect your own Telegram account",
    what: "The app reads prices and sends offers through it. The buyer bots must be in its chats.",
    action: "Connect",
    detail: (step) =>
      step.done ? `${step.count} connected` : "No account connected yet",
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
  dry_run: {
    title: "Do a dry run and read the transcripts",
    what: "The buyer is really talked to; nothing is signed out. It is how the classifier earns trust.",
    action: "Sell",
    detail: (step) => (step.done ? `${step.count} dry run(s) done` : "No dry run yet"),
  },
  live: {
    title: "Turn live runs on for the buyer",
    what: "Per buyer, after a reviewed dry run. Safe mode stays on; each live run opens the door for its own accounts only.",
    action: "Buyers",
    detail: (step) =>
      step.done
        ? `${step.count} live run(s) completed`
        : step.live_buyers
          ? "Live runs allowed — sell from Inventory"
          : "No buyer is allowed to sell live yet",
  },
};

export function GettingStarted({
  data,
  onHide,
  compact,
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
      hint={`${done} of ${data.steps.length} done`}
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
          ? "Every step is done. The checklist stays available from Help."
          : next
            ? `Next: ${COPY[next.key].title.toLowerCase()}.`
            : undefined
      }
    >
      <div className="px-3 pt-3">
        <Progress value={done} max={data.steps.length} tone={data.complete ? "good" : "accent"} />
      </div>
      <ol className={cx("px-1 pb-1 pt-2", compact ? "" : "")}>
        {data.steps.map((step, index) => {
          const copy = COPY[step.key];
          const isNext = next?.key === step.key;
          return (
            <li
              key={step.key}
              className={cx(
                "flex items-start gap-3 rounded-[7px] px-2 py-2",
                isNext && "bg-accent-soft",
              )}
            >
              <span
                className={cx(
                  "mt-px flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold",
                  step.done
                    ? "bg-good text-good-ink"
                    : isNext
                      ? "bg-accent text-accent-ink"
                      : "bg-sunken text-faint ring-1 ring-line-strong",
                )}
              >
                {step.done ? <Icon.Check size={12} {...ICON} /> : index + 1}
              </span>
              <div className="min-w-0 flex-1">
                <p
                  className={cx(
                    "text-[12.5px] font-medium leading-snug",
                    step.done ? "text-muted line-through decoration-line-strong" : "text-ink",
                  )}
                >
                  {copy.title}
                </p>
                {!compact && !step.done && (
                  <p className="mt-0.5 text-[11px] leading-snug text-muted">{copy.what}</p>
                )}
                <p className={cx("mt-0.5 text-[11px]", step.done ? "text-good" : "text-faint")}>
                  {copy.detail(step)}
                </p>
              </div>
              {!step.done && (
                <Button
                  size="sm"
                  variant={isNext ? "primary" : "default"}
                  className="shrink-0"
                  onClick={() => navigate(step.to)}
                >
                  {copy.action}
                  <Icon.ArrowRight size={11} {...ICON} />
                </Button>
              )}
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
