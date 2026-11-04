import { Fragment } from "react";

import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { stepState } from "./stepperState";

/**
 * The one horizontal step strip: a 22 px circle (a tick when done, the number otherwise), the
 * label beside it, a hairline to the next. Imports, Connect account, Connect proxy, the preview
 * review and the gate's setup all draw this, so a step looks like a step everywhere.
 */
export function Stepper({
  steps,
  current,
  size = "md",
  className,
}: {
  steps: { label: string }[];
  /** Zero-based index of the step in progress; `steps.length` means every step is done. */
  current: number;
  size?: "sm" | "md";
  className?: string;
}) {
  return (
    <ol className={cx("scroll-x flex min-w-0 items-center gap-2 overflow-x-auto", className)}>
      {steps.map((step, index) => {
        const state = stepState(index, current);
        return (
          <Fragment key={step.label}>
            {index > 0 && (
              <li aria-hidden="true" className={cx("h-px min-w-4 flex-1", state === "todo" ? "bg-line" : "bg-accent-line")} />
            )}
            <li
              aria-current={state === "active" ? "step" : undefined}
              className="flex shrink-0 items-center gap-2"
            >
              <span
                className={cx(
                  "motion-fast flex shrink-0 items-center justify-center rounded-full font-mono font-semibold",
                  size === "sm" ? "h-[18px] w-[18px] text-2xs" : "h-[22px] w-[22px] text-xs",
                  state === "done" && "bg-accent text-accent-ink",
                  state === "active" && "border border-accent bg-accent-soft text-accent",
                  state === "todo" && "border border-line-strong bg-surface text-muted",
                )}
              >
                {state === "done" ? <Icon.Check size={size === "sm" ? 10 : 12} {...ICON} strokeWidth={2.5} /> : index + 1}
              </span>
              <span
                className={cx(
                  "whitespace-nowrap",
                  size === "sm" ? "text-xs" : "text-sm",
                  state === "active" ? "font-medium text-ink" : "text-muted",
                )}
              >
                {step.label}
              </span>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}
