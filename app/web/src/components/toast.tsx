/**
 * Top-right notifications.
 *
 * Rules, because a toast that behaves badly is worse than no toast:
 *
 * * **Success goes quickly, failure lingers.** A confirmation you missed costs nothing; an
 *   error you missed costs an account. Errors stay far longer — but they do go, because
 *   the stack sits over the top-right corner, which is where close buttons and primary
 *   actions live, and a toast that never leaves eventually blocks the thing it is telling
 *   you to fix.
 * * **Never the only place something is said.** A toast is a nicety on top of the screen
 *   updating — never the sole record of what happened. Every error here is also rendered
 *   in place, which is what makes a finite lifetime safe.
 * * **No secrets.** The same rule as the logs: phone numbers arrive already masked, and
 *   nothing here formats a credential.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";

import { Alert, Check, Info, X } from "./icons";
import { setMutationErrorReporter } from "./mutationErrors";

type Tone = "success" | "error" | "info";

type Toast = { id: number; tone: Tone; title: string; body?: string };

type ToastApi = {
  success: (title: string, body?: string) => void;
  error: (title: string, body?: string) => void;
  info: (title: string, body?: string) => void;
  dismiss: (id: number) => void;
};

const ToastContext = createContext<ToastApi | null>(null);

const LIFETIME: Record<Tone, number> = {
  success: 4500,
  info: 6000,
  error: 20_000, // long enough to read twice; short enough not to camp on the corner
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (tone: Tone, title: string, body?: string) => {
      const id = nextId.current++;
      // Six is all that fits without covering the toolbar underneath.
      setToasts((current) => [...current.slice(-5), { id, tone, title, body }]);
      setTimeout(() => dismiss(id), LIFETIME[tone]);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      success: (title, body) => push("success", title, body),
      error: (title, body) => push("error", title, body),
      info: (title, body) => push("info", title, body),
      dismiss,
    }),
    [push, dismiss],
  );

  // Every write that fails without a word of its own comes out here. The `QueryClient` is
  // built outside React, so it cannot reach this hook; it calls the module beside this one,
  // and this is where that module learns how to speak.
  useEffect(() => {
    setMutationErrorReporter(api.error);
    return () => setMutationErrorReporter(null);
  }, [api]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        className="pointer-events-none fixed right-4 top-4 z-[120] flex w-[360px] max-w-[calc(100vw-2rem)] flex-col gap-2"
        role="status"
        aria-live="polite"
      >
        {toasts.map((toast) => (
          <ToastCard key={toast.id} toast={toast} onDismiss={() => dismiss(toast.id)} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

const TONE: Record<Tone, { bar: string; icon: ReactNode; ring: string }> = {
  success: { bar: "bg-good", icon: <Check size={14} />, ring: "text-good" },
  error: { bar: "bg-bad", icon: <Alert size={14} />, ring: "text-bad" },
  info: { bar: "bg-accent", icon: <Info size={14} />, ring: "text-accent" },
};

function ToastCard({ toast, onDismiss }: { toast: Toast; onDismiss: () => void }) {
  const tone = TONE[toast.tone];
  return (
    <div className="toast-in pointer-events-auto flex overflow-hidden rounded-[8px] border border-line bg-raised shadow-lg">
      <div className={`w-1 shrink-0 ${tone.bar}`} />
      <div className="flex min-w-0 flex-1 items-start gap-2.5 px-3 py-2.5">
        <span className={`mt-0.5 shrink-0 ${tone.ring}`}>{tone.icon}</span>
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-semibold leading-snug text-ink">{toast.title}</p>
          {toast.body && (
            <p className="mt-0.5 break-words text-[12px] leading-snug text-muted">{toast.body}</p>
          )}
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss"
          className="-mr-1 mt-0.5 shrink-0 rounded p-0.5 text-faint hover:bg-sunken hover:text-ink"
        >
          <X size={13} />
        </button>
      </div>
    </div>
  );
}

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error("useToast outside ToastProvider");
  return api;
}
