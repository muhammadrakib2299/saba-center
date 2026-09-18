/**
 * The last-resort reporter for a write that failed.
 *
 * **Why this exists.** Every mutation on these screens declares `onSuccess` and invalidates
 * what it changed; a good few declare nothing else. `useMutation` catches the rejection and
 * parks it in `toggle.isError`, and a component that never reads that flag shows *nothing at
 * all*: the button re-enables, the row does not move, and the operator has every reason to
 * believe the thing happened. On the Prices page that read as "DE is shut for this buyer"
 * while the next run sent numbers there — the exact outcome §242 exists to prevent — and the
 * route is permission-gated, so an operator without `buyers.manage` hit it every time.
 *
 * A `MutationCache` `onError` in `main.tsx` catches all of them. It cannot call `useToast`,
 * because the `QueryClient` is built outside React and the `ToastProvider` lives inside it —
 * so the provider registers itself here on mount and the cache calls whatever is registered.
 *
 * **It is a net, not a design.** A mutation whose failure needs words of its own still says
 * them in place; this only guarantees that no failure is completely silent.
 */

type Report = (title: string, body?: string) => void;

let report: Report | null = null;

/** Called by `ToastProvider` on mount. The last one registered wins; there is one. */
export function setMutationErrorReporter(fn: Report | null): void {
  report = fn;
}

/**
 * Say that a write failed, in the words the server used.
 *
 * Falls back to the browser console when nothing is registered — during the first render, or
 * if the provider is ever unmounted — because a silent failure is the thing being fixed.
 */
export function reportMutationError(error: unknown): void {
  const problem = (error as { problem?: { title?: string; detail?: string } })?.problem;
  const title = problem?.title || "That did not go through";
  const body = problem?.detail || (error instanceof Error ? error.message : undefined);
  if (report) {
    report(title, body);
    return;
  }
  console.error("mutation failed", title, body ?? "");
}
