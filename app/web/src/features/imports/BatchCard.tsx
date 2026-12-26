/**
 * What a batch came to, in one card: the same one over the folder box, at the end of an import and
 * at the head of its report (D270). They were a banner of figures, a row of four tiles and a second
 * banner, and each counted something a little different.
 *
 * The figures are parts of one total (`batchWords.ts`), so the bar over them is the whole batch and
 * nothing in it is counted twice. A figure is also the way to its accounts.
 */

import type { ReactNode } from "react";

import { MiniStack } from "../../components/charts";
import { Tooltip } from "../../components/tooltip";
import { cx } from "../../components/ui";
import type { Part } from "./batchWords";

export function Figures({
  parts,
  onOpen,
  className,
}: {
  parts: Part[];
  /** Show one part's accounts. Without it the figures are only read. */
  onOpen?: (key: string) => void;
  className?: string;
}) {
  if (parts.length === 0) return null;
  return (
    <div className={cx("flex flex-col gap-2", className)}>
      <MiniStack parts={parts} height={6} />
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {parts.map((one) => {
          const said = (
            <>
              <span aria-hidden="true" className="size-2 shrink-0 rounded-sm" style={{ background: one.color }} />
              <b className="font-mono font-semibold tabular-nums text-ink">{one.value.toLocaleString("en-US")}</b>
              <span className="text-muted">{one.label}</span>
            </>
          );
          return (
            <li key={one.key}>
              {onOpen ? (
                <Tooltip tip="Show these accounts in Inventory">
                  <button
                    type="button"
                    className="press inline-flex items-center gap-1.5 rounded underline-offset-2 hover:underline"
                    onClick={() => onOpen(one.key)}
                  >
                    {said}
                  </button>
                </Tooltip>
              ) : (
                <span className="inline-flex items-center gap-1.5">{said}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const TONE = { good: "text-good", warn: "text-warn", bad: "text-bad", neutral: "text-muted" };

export function BatchCard({
  icon,
  tone,
  title,
  body,
  parts,
  actions,
  onOpen,
  className,
}: {
  icon: ReactNode;
  tone: keyof typeof TONE;
  title: ReactNode;
  body?: ReactNode;
  parts: Part[];
  actions?: ReactNode;
  onOpen?: (key: string) => void;
  className?: string;
}) {
  return (
    <section className={cx("rounded-panel border border-line bg-sunken px-3 py-2.5", className)}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <span className={cx("mt-px shrink-0", TONE[tone])}>{icon}</span>
        <div className="min-w-[220px] flex-1">
          <p className="text-base font-semibold text-ink">{title}</p>
          {body && <p className="mt-0.5 text-sm leading-snug text-muted">{body}</p>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-1">{actions}</div>}
      </div>
      <Figures parts={parts} onOpen={onOpen} className="mt-2.5" />
    </section>
  );
}
