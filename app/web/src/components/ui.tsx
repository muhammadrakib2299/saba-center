/**
 * The small shared vocabulary: pills, cells, states, dialogs.
 *
 * Deliberately hand-written for P0. shadcn/ui primitives arrive in P2, when menus,
 * comboboxes and the destructive confirmation dialog justify them — not before.
 *
 * Design rules enforced here (docs/UI-UX.md §1):
 *   density over decoration · one accent · colour reserved for meaning ·
 *   state is never colour alone · phones masked by default.
 */

import type { ReactNode } from "react";
import { useEffect, useState } from "react";

export const cx = (...parts: (string | false | null | undefined)[]) =>
  parts.filter(Boolean).join(" ");

/* -------------------------------------------------------------- status pills */

const AVAILABILITY_STYLE: Record<string, string> = {
  sellable: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 ring-emerald-500/25",
  unverified: "bg-slate-500/10 text-slate-700 dark:text-slate-300 ring-slate-500/25",
  held: "bg-amber-500/10 text-amber-700 dark:text-amber-300 ring-amber-500/25",
  locked_2fa: "bg-violet-500/10 text-violet-700 dark:text-violet-300 ring-violet-500/25",
  offered: "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 ring-indigo-500/25",
  sold: "bg-teal-500/10 text-teal-700 dark:text-teal-300 ring-teal-500/25",
  quarantined: "bg-rose-500/10 text-rose-700 dark:text-rose-300 ring-rose-500/25",
};

const LIVENESS_STYLE: Record<string, string> = {
  alive: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 ring-emerald-500/25",
  unknown: "bg-slate-500/10 text-slate-600 dark:text-slate-400 ring-slate-500/25",
  dead: "bg-rose-500/10 text-rose-700 dark:text-rose-300 ring-rose-500/25",
  banned: "bg-rose-600/15 text-rose-800 dark:text-rose-300 ring-rose-600/30",
};

export function Pill({ value, kind = "availability" }: { value: string; kind?: "availability" | "liveness" }) {
  const styles = kind === "liveness" ? LIVENESS_STYLE : AVAILABILITY_STYLE;
  const label = value.replace(/_/g, " ");
  return (
    <span
      className={cx(
        "inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset whitespace-nowrap",
        styles[value] ?? "bg-slate-500/10 text-slate-600 ring-slate-500/25",
      )}
    >
      {label}
    </span>
  );
}

/* --------------------------------------------------------------------- cells */

/** Masked by default: screens get shared. Click to reveal, briefly. */
export function PhoneCell({ phone, masked }: { phone: string; masked: string }) {
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    if (!revealed) return;
    const timer = setTimeout(() => setRevealed(false), 10_000);
    return () => clearTimeout(timer);
  }, [revealed]);

  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        setRevealed((value) => !value);
      }}
      title={revealed ? "Hide" : "Reveal for 10 seconds"}
      className="font-mono text-[13px] tabular-nums text-slate-800 hover:text-indigo-600 dark:text-slate-200 dark:hover:text-indigo-400"
    >
      {revealed ? `+${phone}` : masked}
    </button>
  );
}

const FLAG_BASE = 0x1f1e6;
export function CountryCell({ iso, source }: { iso: string | null; source?: string }) {
  if (!iso) {
    return (
      <span className="text-slate-400" title="No reliable country — excluded from country-targeted runs (R4)">
        ??
      </span>
    );
  }
  const flag = String.fromCodePoint(
    ...iso.toUpperCase().split("").map((c) => FLAG_BASE + c.charCodeAt(0) - 65),
  );
  return (
    <span className="whitespace-nowrap" title={source === "sidecar" ? "from the sidecar, not the number" : undefined}>
      <span className="mr-1">{flag}</span>
      <span className="uppercase text-slate-600 dark:text-slate-300">{iso}</span>
      {source === "sidecar" && <span className="ml-1 text-amber-500" title="sidecar fallback">*</span>}
    </span>
  );
}

export function RelativeTime({ value }: { value: string | null }) {
  if (!value) return <span className="text-slate-400">never</span>;
  const then = new Date(value);
  const minutes = Math.round((Date.now() - then.getTime()) / 60000);
  const label =
    minutes < 1 ? "just now"
    : minutes < 60 ? `${minutes}m ago`
    : minutes < 60 * 24 ? `${Math.round(minutes / 60)}h ago`
    : `${Math.round(minutes / 1440)}d ago`;
  return <span title={then.toLocaleString()}>{label}</span>;
}

/* -------------------------------------------------------------------- states */

export function EmptyState({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-16 text-center">
      <p className="text-sm font-medium text-slate-700 dark:text-slate-200">{title}</p>
      {hint && <p className="max-w-md text-sm text-slate-500">{hint}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const problem = (error as { problem?: { code: string; detail: string; correlation_id: string } })?.problem;
  return (
    <div className="m-4 rounded border border-rose-300 bg-rose-50 p-4 dark:border-rose-900 dark:bg-rose-950/40">
      <p className="text-sm font-medium text-rose-800 dark:text-rose-200">
        {problem?.detail ?? (error as Error)?.message ?? "Something went wrong."}
      </p>
      <p className="mt-1 font-mono text-xs text-rose-600 dark:text-rose-400">
        {problem?.code}
        {problem?.correlation_id ? ` · ${problem.correlation_id}` : ""}
      </p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-3 text-sm font-medium text-rose-800 underline dark:text-rose-200">
          Try again
        </button>
      )}
    </div>
  );
}

export function Skeleton({ rows = 8 }: { rows?: number }) {
  return (
    <div className="divide-y divide-slate-200 dark:divide-slate-800">
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="flex h-9 items-center gap-4 px-3">
          <div className="h-3 w-28 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div className="h-3 w-10 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div className="h-3 w-20 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          <div className="h-3 w-16 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ controls */

export function Button({
  variant = "default",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "default" | "primary" | "danger" | "ghost" }) {
  const styles = {
    default:
      "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800",
    primary: "bg-indigo-600 text-white hover:bg-indigo-500 disabled:bg-indigo-400",
    danger: "bg-rose-600 text-white hover:bg-rose-500",
    ghost: "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
  }[variant];
  return (
    <button
      {...props}
      className={cx(
        "inline-flex h-8 items-center gap-1.5 rounded px-3 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
        styles,
        className,
      )}
    />
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export const inputClass =
  "h-8 w-full rounded border border-slate-300 bg-white px-2 text-sm text-slate-800 outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";

/* -------------------------------------------------------------------- dialog */

export function Modal({
  title,
  onClose,
  children,
  footer,
  wide,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "flex max-h-[85vh] w-full flex-col rounded-lg border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900",
          wide ? "max-w-3xl" : "max-w-lg",
        )}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</h2>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
            ✕
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-4 py-4">{children}</div>
        {footer && (
          <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-4 py-3 dark:border-slate-800">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30" onClick={onClose}>
      <aside
        onClick={(event) => event.stopPropagation()}
        className="flex h-full w-full max-w-xl flex-col border-l border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="font-mono text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</h2>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
            ✕
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto p-4">{children}</div>
      </aside>
    </div>
  );
}


/** Integer cents, formatted. The API never sends a float and neither does this. */
export function money(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined) return "—";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const symbol = currency === "USD" ? "$" : `${currency} `;
  return `${sign}${symbol}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}
