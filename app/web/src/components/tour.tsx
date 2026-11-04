/**
 * The site tour.
 *
 * A spotlight that walks a new operator through the screens in the order the work
 * happens, with one sentence per stop about what the thing is and what it needs before
 * it will do anything. No library: the whole mechanism is one fixed rectangle with a
 * viewport-sized box-shadow, a card positioned beside it, and a list of steps that name
 * a route and a `data-tour` anchor.
 *
 * A step may point at an element on another screen; the tour navigates there and waits
 * for the anchor to appear. If it never does (an empty table, a hidden panel), the card is
 * drawn centred and the text still reads — a tour must never dead-end.
 */

import type { ReactNode } from "react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { Button, IconButton, Kbd, useOverlayLayer } from "./ui";

export type TourStep = {
  /** `data-tour` value of the element to spotlight. Omit for a centred card. */
  target?: string;
  /** Route to navigate to before looking for the target. */
  route?: string;
  title: string;
  body: ReactNode;
  placement?: "right" | "left" | "bottom" | "top";
};

type TourApi = {
  start: (steps: TourStep[], name?: string) => void;
  stop: () => void;
  active: boolean;
};

const TourContext = createContext<TourApi | null>(null);

const DONE_KEY = "tgsell.tour.done";

export function tourDone(name = "main"): boolean {
  try {
    return (JSON.parse(localStorage.getItem(DONE_KEY) ?? "[]") as string[]).includes(name);
  } catch {
    return false;
  }
}

function markDone(name: string) {
  try {
    const list = JSON.parse(localStorage.getItem(DONE_KEY) ?? "[]") as string[];
    if (!list.includes(name)) localStorage.setItem(DONE_KEY, JSON.stringify([...list, name]));
  } catch {
    // Nothing to do: the tour simply offers itself again next time.
  }
}

export function resetTours() {
  try {
    localStorage.removeItem(DONE_KEY);
  } catch {
    // ignore
  }
}

export function TourProvider({ children }: { children: ReactNode }) {
  const [steps, setSteps] = useState<TourStep[] | null>(null);
  const [name, setName] = useState("main");
  const [index, setIndex] = useState(0);

  const start = useCallback((next: TourStep[], tourName = "main") => {
    setSteps(next);
    setName(tourName);
    setIndex(0);
  }, []);
  const stop = useCallback(() => {
    setSteps(null);
    markDone(name);
  }, [name]);

  const value = useMemo<TourApi>(() => ({ start, stop, active: steps !== null }), [start, stop, steps]);

  return (
    <TourContext.Provider value={value}>
      {children}
      {steps && (
        <TourOverlay
          steps={steps}
          index={index}
          onIndex={setIndex}
          onStop={stop}
        />
      )}
    </TourContext.Provider>
  );
}

export function useTour(): TourApi {
  const value = useContext(TourContext);
  if (!value) throw new Error("useTour outside TourProvider");
  return value;
}

type Rect = { top: number; left: number; width: number; height: number };

function TourOverlay({
  steps,
  index,
  onIndex,
  onStop,
}: {
  steps: TourStep[];
  index: number;
  onIndex: (next: number) => void;
  onStop: () => void;
}) {
  const step = steps[index];
  const navigate = useNavigate();
  const location = useLocation();
  const [rect, setRect] = useState<Rect | null>(null);
  const [card, setCard] = useState<{ top: number; left: number } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const last = index === steps.length - 1;

  // Go where the step lives. A route may carry a query (`/settings?tab=safety`), so the
  // comparison includes the search string.
  const here = location.pathname + location.search;
  useEffect(() => {
    if (!step.route) return;
    const wantsQuery = step.route.includes("?");
    const current = wantsQuery ? here : location.pathname;
    if (current !== step.route) navigate(step.route);
  }, [step, here, location.pathname, navigate]);

  // Find and follow the target. Polled briefly, because the page it lives on may still
  // be fetching; then tracked on resize and scroll.
  useLayoutEffect(() => {
    let cancelled = false;
    let attempts = 0;
    let observer: ResizeObserver | null = null;
    const PAD = 6;

    const place = (element: HTMLElement) => {
      const box = element.getBoundingClientRect();
      setRect({
        top: box.top - PAD,
        left: box.left - PAD,
        width: box.width + PAD * 2,
        height: box.height + PAD * 2,
      });
    };

    const measure = () => {
      if (cancelled) return;
      const element = step.target
        ? document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`)
        : null;
      if (element) {
        const box = element.getBoundingClientRect();
        if (box.width > 0 && box.height > 0) {
          element.scrollIntoView({ block: "nearest", inline: "nearest" });
          place(element);
          // A panel that is still loading grows a moment later; the spotlight follows it
          // rather than freezing around the skeleton it found first.
          observer = new ResizeObserver(() => !cancelled && place(element));
          observer.observe(element);
          return;
        }
      }
      if (attempts++ < 25) {
        setTimeout(measure, 120);
      } else {
        setRect(null);
      }
    };
    setRect(null);
    measure();
    window.addEventListener("resize", measure);
    return () => {
      cancelled = true;
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [step, location.pathname]);

  // Place the card beside the rectangle, inside the viewport.
  useLayoutEffect(() => {
    const element = cardRef.current;
    if (!element) return;
    const width = element.offsetWidth;
    const height = element.offsetHeight;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const GAP = 14;
    if (!rect) {
      setCard({ top: Math.max(16, (vh - height) / 2), left: Math.max(16, (vw - width) / 2) });
      return;
    }
    const placement = step.placement ?? (rect.left + rect.width + GAP + width < vw ? "right" : "bottom");
    let top = rect.top;
    let left = rect.left;
    if (placement === "right") {
      left = rect.left + rect.width + GAP;
      top = rect.top;
    } else if (placement === "left") {
      left = rect.left - width - GAP;
      top = rect.top;
    } else if (placement === "bottom") {
      left = rect.left;
      top = rect.top + rect.height + GAP;
    } else {
      left = rect.left;
      top = rect.top - height - GAP;
    }
    left = Math.min(Math.max(12, left), vw - width - 12);
    top = Math.min(Math.max(12, top), vh - height - 12);
    setCard({ top, left });
  }, [rect, step, index]);

  // On the overlay stack: Escape ends the tour, and only the tour.
  useOverlayLayer(true, onStop);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowRight" || event.key === "Enter") {
        event.preventDefault();
        if (last) onStop();
        else onIndex(index + 1);
      } else if (event.key === "ArrowLeft" && index > 0) {
        event.preventDefault();
        onIndex(index - 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, last, onIndex, onStop]);

  return (
    <>
      {rect ? (
        <div
          className="spotlight"
          style={{ top: rect.top, left: rect.left, width: rect.width, height: rect.height }}
        />
      ) : (
        <div className="scrim-in fixed inset-0 z-[90]" style={{ background: "var(--scrim)" }} />
      )}
      {/* A click anywhere outside the card is swallowed, so the page underneath cannot be
          driven by accident halfway through a step. */}
      <div className="fixed inset-0 z-[91]" onClick={() => undefined} />
      <div
        ref={cardRef}
        className={cx("float dialog-in fixed z-[95] w-[360px] p-4", !card && "invisible")}
        style={card ?? undefined}
        role="dialog"
        aria-label={step.title}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-control bg-accent-soft text-accent">
              <Icon.Tour size={15} {...ICON} />
            </span>
            <span className="text-xs font-medium text-faint">
              Step {index + 1} of {steps.length}
            </span>
          </div>
          <IconButton size="sm" label="End the tour" onClick={onStop} className="-mr-1 -mt-1">
            <Icon.X size={13} {...ICON} />
          </IconButton>
        </div>
        <h3 className="mt-2.5 text-md font-semibold leading-snug text-ink">{step.title}</h3>
        <div className="mt-1.5 text-base leading-relaxed text-muted">{step.body}</div>

        <div className="mt-3.5 flex items-center gap-1">
          {steps.map((_, dot) => (
            <span
              key={dot}
              className={cx(
                "h-[5px] rounded-full transition-all",
                dot === index ? "w-4 bg-accent" : "w-[5px] bg-line-strong",
              )}
            />
          ))}
        </div>

        <div className="mt-3 flex items-center justify-between gap-2">
          <button type="button" onClick={onStop} className="text-sm text-muted hover:text-ink">
            Skip the tour
          </button>
          <span className="flex items-center gap-1.5">
            {index > 0 && (
              <Button size="sm" onClick={() => onIndex(index - 1)}>
                Back
              </Button>
            )}
            <Button size="sm" variant="primary" onClick={() => (last ? onStop() : onIndex(index + 1))}>
              {last ? "Finish" : "Next"}
              {!last && <Icon.ArrowRight size={12} {...ICON} />}
            </Button>
          </span>
        </div>
        <p className="mt-2 flex items-center gap-1 text-xs text-faint">
          <Kbd>→</Kbd> next · <Kbd>←</Kbd> back · <Kbd>Esc</Kbd> close
        </p>
      </div>
    </>
  );
}
