import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { cx } from "./cx";
import { stripState, stripText } from "./statusStripText";
import { Tooltip } from "./tooltip";

/** The port this window talks to, as the address bar has it. */
function currentPort(): number {
  const port = Number(window.location.port);
  if (port) return port;
  return window.location.protocol === "https:" ? 443 : 80;
}

/** Shared live system status used by the global footer strip and pages that host a unified footer. */
export function useStatusSummary() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats, refetchInterval: 30_000 });
  // A hung request never settles, so nothing re-renders; the clock does it instead.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 5_000);
    return () => window.clearInterval(timer);
  }, []);

  const state = stripState(health, now);
  const alive = stats.data?.by_liveness?.alive;
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });
  const text = stripText(health.data && { ...health.data, alive }, state, currentPort(), session.data);
  return { health, stats, session, text, state };
}

/**
 * Compact inline status badge for screens whose own footer replaces the global `StatusStrip`
 * (such as `/inventory`, keeping a single footer bar at the bottom of the window).
 */
export function StatusIndicator() {
  const { state, text } = useStatusSummary();
  const dotClass =
    text.tone === "good"
      ? "bg-good"
      : text.tone === "warn"
        ? "bg-warn"
        : text.tone === "bad"
          ? "bg-bad"
          : "bg-faint";
  const label =
    state === "loading"
      ? "Checking…"
      : state === "error"
        ? "Not answering"
        : text.tone === "bad"
          ? "Issue"
          : text.tone === "warn"
            ? "Offline mode"
            : "Online";
  const tipLines = [text.left, text.right, text.title].filter(Boolean).join("\n");

  return (
    <Tooltip tip={<span className="whitespace-pre-line">{tipLines}</span>} focusable>
      <span
        tabIndex={0}
        role="status"
        aria-live="polite"
        className="inline-flex h-6 cursor-default items-center gap-1.5 rounded-control border border-line bg-sunken px-2 font-mono text-2xs font-medium text-muted select-none"
      >
        <span aria-hidden="true" className={cx("h-1.5 w-1.5 shrink-0 rounded-full", dotClass)} />
        <span className={cx(text.tone === "bad" && "text-bad", text.tone === "warn" && "text-warn")}>
          {label}
        </span>
      </span>
    </Tooltip>
  );
}

/**
 * The strip at the foot of the window: online and port, worker, safe mode; alive over
 * accounts and the version. Every word is what `/health` said in the last three polls, and a
 * server that stopped answering reads "not answering" with no counts left behind.
 */
export function StatusStrip() {
  const { text } = useStatusSummary();

  return (
    <footer
      role="contentinfo"
      aria-live="polite"
      className="flex h-6 shrink-0 select-none items-center justify-between gap-4 border-t border-line bg-sunken px-3 font-mono text-xs text-muted"
    >
      <span className="flex min-w-0 items-center gap-2">
        <span
          aria-hidden="true"
          className={cx(
            "h-1.5 w-1.5 shrink-0 rounded-full",
            text.tone === "good"
              ? "bg-good"
              : text.tone === "warn"
                ? "bg-warn"
                : text.tone === "bad"
                  ? "bg-bad"
                  : "bg-faint",
          )}
        />
        {text.title ? (
          // What `/health` says is wrong, in full: the strip only has room to count it.
          <Tooltip tip={<span className="whitespace-pre-line">{text.title}</span>} focusable>
            <span className={cx("truncate", text.tone === "warn" ? "text-warn" : "text-bad")}>{text.left}</span>
          </Tooltip>
        ) : (
          <span className={cx("truncate", text.tone === "bad" && "text-bad")}>{text.left}</span>
        )}
      </span>
      {text.right && <span className="shrink-0 truncate">{text.right}</span>}
    </footer>
  );
}
