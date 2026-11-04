/**
 * A tooltip: a short sentence about the thing under the pointer, or under the keyboard (§251).
 *
 * The app carried 190 native `title`s, and several were the only place a fact was stated: why a
 * menu item is disabled, what a state means, when a window closes. A native title waits about a
 * second, cannot be styled, and never appears for the keyboard or a touch screen. This one:
 *
 *  - opens 400ms after the pointer arrives, or at once if another tip has just been showing;
 *  - opens at once on keyboard focus (not on a click's focus: the click already said why);
 *  - stays open while the pointer crosses from its trigger into it, so it can be read and
 *    selected (WCAG 1.4.13), and closes on Escape before any dialog or menu behind it does;
 *  - on a touch screen, a tap on a trigger that does nothing else toggles it;
 *  - describes its trigger: `aria-describedby` names the sentence, which stays in the document
 *    the whole time, so a screen reader hears it with the focus rather than after it.
 *
 * Wrap exactly one element. With an empty `tip` the element comes back untouched, so a
 * conditional title reads `tip={blocked ? "why" : undefined}`. A tip that only repeats text the
 * trigger truncates takes `whenClipped`: it opens only while the text is actually cut short.
 *
 * **A disabled button with a tip is disabled with `aria-disabled` instead.** A `disabled`
 * button leaves the tab order, which is why a reason on one could never be reached by the
 * keyboard. Here it stays focusable, looks disabled (`styles.css`), and a click on it — or the
 * Enter that would submit its form — is stopped before it reaches anything.
 */

import {
  Children,
  cloneElement,
  isValidElement,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type MouseEvent,
  type PointerEvent,
  type ReactElement,
  type ReactNode,
  type Ref,
} from "react";

import { staysShut } from "./tooltipClip";
import { createPortal } from "react-dom";

export type TooltipSide = "top" | "bottom" | "right" | "left";

const OPEN_DELAY = 400;
/** After one tip closes, the next opens at once for this long: moving along a row of icons
 *  reads each label without waiting on every one. */
const WARM_FOR = 500;
/** Time to cross the gap from the trigger into the bubble without it closing. */
const CLOSE_DELAY = 120;
const GAP = 6;
const EDGE = 8;
const OPPOSITE = { top: "bottom", bottom: "top", right: "left", left: "right" } as const;
const INTERACTIVE = "button, a[href], input, select, textarea, summary, [role=button], [role=menuitem], [role=tab]";

/** The one open tip. Opening another closes it, so two never overlap. */
let current: { id: string; close: () => void } | null = null;
let lastClosedAt = 0;

/** Every tip's sentence lives here, hidden, for `aria-describedby` to point at. The bubble on
 *  screen is a picture of it and is hidden from assistive technology, so nothing is read twice. */
let sentences: HTMLElement | null = null;
function sentenceRoot(): HTMLElement | null {
  if (typeof document === "undefined") return null;
  if (!sentences?.isConnected) {
    sentences = document.createElement("div");
    sentences.hidden = true;
    sentences.setAttribute("data-tooltips", "");
    document.body.appendChild(sentences);
  }
  return sentences;
}

function assign<T>(ref: Ref<T> | undefined, value: T | null) {
  if (typeof ref === "function") ref(value);
  else if (ref && typeof ref === "object") (ref as { current: T | null }).current = value;
}

function stop(event: MouseEvent) {
  event.preventDefault();
  event.stopPropagation();
}

export function Tooltip({
  tip,
  children,
  side = "top",
  focusable = false,
  describes = true,
  whenClipped = false,
}: {
  tip: ReactNode;
  children: ReactElement;
  /** Where the bubble prefers to sit; it flips when there is no room there. */
  side?: TooltipSide;
  /** Put a trigger that is not already focusable into the tab order, so the keyboard can reach
   *  the sentence. For a fact stated nowhere else — not for every cell of a table, where the
   *  row's drawer carries the same facts and a tab stop per cell would bury the page. */
  focusable?: boolean;
  /** `false` when the tip is the trigger's *name* rather than a description of it — an icon
   *  button already named by `aria-label` would otherwise be read out twice. */
  describes?: boolean;
  /** The tip is the trigger's own text, in full: open only while the trigger cuts it short, and
   *  describe nothing, since the text is already the trigger's content. */
  whenClipped?: boolean;
}) {
  const id = useId();
  const node = useRef<HTMLElement | null>(null);
  const bubble = useRef<HTMLDivElement | null>(null);
  const timers = useRef<{ open?: number; close?: number }>({});
  /** Set by a press on the trigger, cleared when the pointer leaves: a click hides the tip and
   *  it does not come back under the same pointer. */
  const pressed = useRef(false);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);

  const clear = () => {
    window.clearTimeout(timers.current.open);
    window.clearTimeout(timers.current.close);
    timers.current = {};
  };
  const hide = useCallback(() => {
    clear();
    setOpen(false);
  }, []);
  const show = useCallback(() => {
    clear();
    if (current && current.id !== id) current.close();
    current = { id, close: hide };
    setOpen(true);
  }, [id, hide]);

  useEffect(
    () => () => {
      clear();
      if (current?.id === id) current = null;
    },
    [id],
  );

  // While open: Escape closes the tip and nothing else (capture, ahead of every dialog's own
  // listener); a press anywhere else, a scroll, a resize or leaving the window closes it too.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      hide();
    };
    const onPress = (event: Event) => {
      const target = event.target as Node;
      if (node.current?.contains(target) || bubble.current?.contains(target)) return;
      hide();
    };
    // A scroll *inside* the bubble is someone reading a tip too tall for the window (§271).
    const onScroll = (event: Event) => {
      if (bubble.current?.contains(event.target as Node)) return;
      hide();
    };
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPress, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", hide);
    window.addEventListener("blur", hide);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPress, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", hide);
      window.removeEventListener("blur", hide);
      lastClosedAt = Date.now();
      if (current?.id === id) current = null;
    };
  }, [open, hide, id]);

  // Placed against the trigger's rect, after the bubble has a size to measure: preferred side
  // first, the opposite side if that has no room, and clamped inside the window either way.
  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return;
    }
    const anchor = node.current?.getBoundingClientRect();
    const box = bubble.current;
    if (!anchor || !box) return;
    const width = box.offsetWidth;
    const height = box.offsetHeight;
    const room = {
      top: anchor.top - GAP - height >= EDGE,
      bottom: anchor.bottom + GAP + height <= window.innerHeight - EDGE,
      right: anchor.right + GAP + width <= window.innerWidth - EDGE,
      left: anchor.left - GAP - width >= EDGE,
    };
    const placed: TooltipSide = room[side]
      ? side
      : room[OPPOSITE[side]]
        ? OPPOSITE[side]
        : room.top
          ? "top"
          : "bottom";
    let top: number;
    let left: number;
    if (placed === "top" || placed === "bottom") {
      top = placed === "top" ? anchor.top - GAP - height : anchor.bottom + GAP;
      left = anchor.left + anchor.width / 2 - width / 2;
    } else {
      left = placed === "right" ? anchor.right + GAP : anchor.left - GAP - width;
      top = anchor.top + anchor.height / 2 - height / 2;
    }
    // Clamped into the window with its *start* winning: a bubble taller than the window began
    // above the top, where its first lines could not be reached, and any scroll closed it
    // (§271). It is capped at the window's height now and scrolls inside itself.
    setAt({
      top: Math.max(EDGE, Math.min(top, window.innerHeight - height - EDGE)),
      left: Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE)),
    });
  }, [open, side, tip]);

  const child = Children.only(children);
  const props = (isValidElement(child) ? child.props : {}) as Record<string, unknown> & {
    ref?: Ref<HTMLElement>;
    disabled?: boolean;
    tabIndex?: number;
  };
  const theirRef = props.ref;
  const setNode = useMemo(
    () => (element: HTMLElement | null) => {
      node.current = element;
      assign(theirRef, element);
    },
    [theirRef],
  );

  const empty = tip === null || tip === undefined || tip === false || tip === "";
  if (empty || !isValidElement(child)) return children;

  const theirs = (name: string) => props[name] as ((event: never) => void) | undefined;
  const chain =
    <E,>(name: string, ours: (event: E) => void) =>
    (event: E) => {
      theirs(name)?.(event as never);
      ours(event);
    };

  const cut = () => {
    const element = node.current;
    return !!element && (element.scrollWidth > element.clientWidth + 1 || element.scrollHeight > element.clientHeight + 1);
  };
  /** Shut while the text is whole and the tip says no more than it (`tooltipClip.ts`). */
  const shut = () => staysShut(whenClipped, cut(), tip, node.current?.textContent ?? "");
  // `pointerover`, not `pointerenter`: it bubbles, so when a trigger sits inside another (a
  // column's sort button inside its heading cell) the inner one claims the event on its way up
  // and the outer one stands aside rather than opening first and being replaced a frame later.
  const onPointerOver = (event: PointerEvent) => {
    const native = event.nativeEvent as globalThis.PointerEvent & { tipClaimed?: boolean };
    if (native.tipClaimed) {
      clear();
      if (open) hide();
      return;
    }
    if (shut()) return;
    native.tipClaimed = true;
    if (event.pointerType === "touch" || pressed.current || open || timers.current.open) return;
    clear();
    if ((current && current.id !== id) || Date.now() - lastClosedAt < WARM_FOR) show();
    else timers.current.open = window.setTimeout(show, OPEN_DELAY);
  };
  const onPointerLeave = (event: PointerEvent) => {
    // A finger lifted from the glass "leaves" too. A tip a tap opened stays until a tap
    // somewhere else, a second tap, Escape or a scroll.
    if (event.pointerType === "touch") return;
    pressed.current = false;
    clear();
    timers.current.close = window.setTimeout(hide, CLOSE_DELAY);
  };
  const onPointerDown = (event: PointerEvent) => {
    const element = event.currentTarget as HTMLElement;
    // "A trigger that does nothing else" — and one *inside* a button does something else: the
    // tap on a next-due row inside the Waiting tile opened the tip and the table's slice at
    // once, and the second tap, to close the tip, closed the slice (§271).
    if (event.pointerType === "touch" && !element.closest(INTERACTIVE)) {
      if (shut()) return;
      if (open) hide();
      else show();
      return;
    }
    pressed.current = true;
    hide();
  };
  const onFocus = (event: FocusEvent) => {
    // The same claim as `onPointerOver`'s, for the keyboard: focus reaches the innermost
    // trigger first and then bubbles, and the outer one used to open over the inner (§271).
    const native = event.nativeEvent as globalThis.FocusEvent & { tipClaimed?: boolean };
    if (native.tipClaimed) return;
    if (shut()) return;
    native.tipClaimed = true;
    if ((event.target as HTMLElement).matches(":focus-visible")) show();
  };

  const disabledButton = child.type === "button" && props.disabled === true;
  const describing = describes && !whenClipped;
  const described = [props["aria-describedby"], describing ? id : null].filter(Boolean).join(" ");

  const trigger = cloneElement(child as ReactElement<Record<string, unknown>>, {
    ref: setNode,
    "aria-describedby": described || undefined,
    onPointerOver: chain("onPointerOver", onPointerOver),
    onPointerLeave: chain("onPointerLeave", onPointerLeave),
    onPointerDown: chain("onPointerDown", onPointerDown),
    onFocus: chain("onFocus", onFocus),
    onBlur: chain("onBlur", hide),
    ...(focusable && props.tabIndex === undefined ? { tabIndex: 0 } : {}),
    ...(disabledButton ? { disabled: false, "aria-disabled": true, onClick: stop } : {}),
  });

  const root = describing ? sentenceRoot() : null;
  return (
    <>
      {trigger}
      {root &&
        createPortal(
          <span id={id} role="tooltip">
            {tip}
          </span>,
          root,
        )}
      {open &&
        createPortal(
          <div
            ref={bubble}
            aria-hidden="true"
            className="pop tip-in fixed z-[110] max-h-[calc(100vh-16px)] max-w-[320px] overflow-y-auto whitespace-pre-line px-2.5 py-1.5 text-sm leading-snug text-ink"
            // Measured before it is placed: hidden for that one frame, never display:none.
            style={{ top: at?.top ?? 0, left: at?.left ?? 0, visibility: at ? "visible" : "hidden" }}
            onPointerEnter={clear}
            onPointerLeave={onPointerLeave}
          >
            {tip}
          </div>,
          document.body,
        )}
    </>
  );
}
