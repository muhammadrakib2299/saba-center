import { BrandMark } from "tgsell-ui";

/** A numero sign: numbers, in a ledger. */
export const Sizes = () => (
  <div className="flex items-end gap-3">
    <BrandMark size={20} />
    <BrandMark size={30} />
    <BrandMark size={44} />
    <BrandMark size={64} />
  </div>
);

/** In the rail's head, on the rail's own dark binding. */
export const OnTheRail = () => (
  <div className="flex items-center gap-2.5 rounded-[10px] bg-rail px-3 py-3" style={{ width: 220 }}>
    <BrandMark size={30} />
    <span className="leading-tight">
      <span className="block text-base font-semibold text-rail-ink">TG Sell</span>
      <span className="block text-xs text-rail-muted">Automations</span>
    </span>
  </div>
);
