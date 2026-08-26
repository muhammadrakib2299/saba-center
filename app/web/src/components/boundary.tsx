/**
 * The last line before a white screen.
 *
 * There was no error boundary anywhere in this app, so any exception thrown during render
 * unmounted the whole tree and left a blank page with no way back but a reload. That is a
 * bad outcome in any app; in one that is mid-way through copying credentials it is a bad
 * outcome at the worst moment.
 *
 * It reports rather than reassures: the message, the component stack, and a copy button,
 * because the operator is also the person who will read the bug report.
 */

import { Component, type ErrorInfo, type ReactNode } from "react";

type Props = {
  children: ReactNode;
  /** Shown above the error. Name the region, so a page-level boundary is distinguishable. */
  where?: string;
};

type State = { error: Error | null; stack: string };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, stack: "" };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Console, not a service: nothing about this machine leaves it (**D16**).
    console.error("[tgsell] render failed", error, info.componentStack);
    this.setState({ stack: info.componentStack ?? "" });
  }

  private reset = () => this.setState({ error: null, stack: "" });

  render(): ReactNode {
    const { error, stack } = this.state;
    if (!error) return this.props.children;

    const report = [
      `${error.name}: ${error.message}`,
      stack.trim(),
      `at ${window.location.pathname}`,
    ]
      .filter(Boolean)
      .join("\n");

    return (
      <div className="flex h-full items-center justify-center overflow-auto bg-app p-6">
        <div className="w-full max-w-lg rounded-[11px] border border-line bg-surface p-5">
          <h2 className="text-[15px] font-semibold text-bad">
            {this.props.where ? `${this.props.where} could not be drawn` : "Something broke"}
          </h2>
          <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted">
            Your data is untouched — this is a display fault, not a failed operation. Nothing
            was written.
          </p>
          <pre className="scroll-area mt-3 max-h-52 overflow-auto rounded-[8px] bg-sunken p-2.5 font-mono text-[11px] leading-relaxed text-ink">
            {report}
          </pre>
          <div className="mt-3.5 flex gap-2">
            <button
              type="button"
              onClick={this.reset}
              className="rounded-[7px] bg-accent px-3 py-1.5 text-[12.5px] font-medium text-accent-ink"
            >
              Try again
            </button>
            <button
              type="button"
              onClick={() => void navigator.clipboard?.writeText(report)}
              className="rounded-[7px] border border-line px-3 py-1.5 text-[12.5px] font-medium text-ink"
            >
              Copy details
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded-[7px] border border-line px-3 py-1.5 text-[12.5px] font-medium text-muted"
            >
              Reload
            </button>
          </div>
        </div>
      </div>
    );
  }
}
