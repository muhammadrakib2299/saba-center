/**
 * A real flag, drawn as SVG.
 *
 * Windows does not ship flag emoji, so a regional-indicator pair renders as two letter
 * tiles — which is how every country cell read "SY SY" in the first pass. These are
 * vector flags from `country-flag-icons`, loaded as one lazy chunk the first time any
 * flag is drawn, so the initial bundle stays the size it was.
 *
 * Until the chunk arrives (or for a code the set does not know) the fallback is a small
 * two-letter tile, which carries the same information without pretending to be a flag.
 */

import type { ComponentType, SVGProps } from "react";
import { useEffect, useState } from "react";

import { cx } from "./ui";
import { Tooltip } from "./tooltip";

type FlagComponent = ComponentType<SVGProps<SVGSVGElement>>;
type FlagModule = Record<string, FlagComponent>;

let flags: FlagModule | null = null;
let loading: Promise<FlagModule> | null = null;
const listeners = new Set<() => void>();

function load(): Promise<FlagModule> {
  if (!loading) {
    loading = import("country-flag-icons/react/3x2").then((module) => {
      flags = module as unknown as FlagModule;
      listeners.forEach((listener) => listener());
      listeners.clear();
      return flags;
    });
  }
  return loading;
}

function useFlags(): FlagModule | null {
  const [, force] = useState(0);
  useEffect(() => {
    if (flags) return;
    const bump = () => force((value) => value + 1);
    listeners.add(bump);
    load().catch(() => undefined);
    return () => {
      listeners.delete(bump);
    };
  }, []);
  return flags;
}

export function Flag({
  iso,
  size = 18,
  className,
  title,
}: {
  iso: string | null | undefined;
  /** Width in pixels; the height follows the 3:2 ratio. */
  size?: number;
  className?: string;
  title?: string;
}) {
  const set = useFlags();
  const code = (iso ?? "").toUpperCase();
  const Glyph = code && set ? set[code] : undefined;
  const height = Math.round((size * 2) / 3);

  if (Glyph) {
    return (
      <Tooltip tip={title}>
        <span
          className={cx(
            "inline-flex shrink-0 items-center overflow-hidden rounded-[3px] ring-1 ring-black/10",
            className,
          )}
          style={{ width: size, height }}
          aria-hidden={title ? undefined : true}
        >
          <Glyph width={size} height={height} style={{ display: "block" }} />
        </span>
      </Tooltip>
    );
  }

  return (
    <Tooltip tip={title}>
      <span
        className={cx(
          "inline-flex shrink-0 items-center justify-center rounded-[3px] bg-neutral-soft font-mono text-2xs font-bold uppercase leading-none text-neutral",
          className,
        )}
        style={{ width: size, height }}
      >
        {code || "??"}
      </span>
    </Tooltip>
  );
}
