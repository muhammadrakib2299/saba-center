import { money, Sparkline } from "tgsell-ui";

const Tile = ({ label, value, children }: { label: string; value: string; children: React.ReactNode }) => (
  <div className="panel px-3.5 py-3" style={{ width: 240 }}>
    <p className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted">{label}</p>
    <p className="mt-1.5 font-mono text-2xl font-medium leading-none text-ink">{value}</p>
    <div className="mt-2">{children}</div>
  </div>
);

/** `zero`: the floor is nothing, so height is size. Right for money. */
export const MoneyFromZero = () => (
  <div className="flex gap-3 bg-app p-3">
    <Tile label="Quoted, 7 days" value={money(12_470)}>
      <Sparkline values={[1390, 1954, 0, 1130, 2780, 1701, 2210]} />
    </Tile>
    <Tile label="Paid, 7 days" value={money(9_880)}>
      <Sparkline values={[1100, 1620, 0, 990, 2380, 1590, 2200]} color="var(--c-good)" fill="var(--c-good-soft)" />
    </Tile>
  </div>
);

/** `range`: the floor is the series' own low, so the shape is the change. Right for a price,
 *  and a flat price draws as one flat line, not a slab. */
export const PriceInRange = () => (
  <div className="flex gap-3 bg-app p-3">
    <Tile label="Germany, TG GET" value={money(140)}>
      <Sparkline values={[125, 125, 130, 135, 130, 140, 140]} baseline="range" />
    </Tile>
    <Tile label="Fiji, TG-LioN" value={money(170)}>
      <Sparkline values={[170, 170, 170, 170, 170, 170, 170]} baseline="range" />
    </Tile>
  </div>
);
