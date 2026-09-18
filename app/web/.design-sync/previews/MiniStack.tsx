import { MiniStack } from "tgsell-ui";

const PARTS = [
  { label: "verified", value: 983, color: "var(--c-good)" },
  { label: "waiting", value: 6, color: "var(--c-warn)" },
  { label: "blocked", value: 2, color: "var(--c-bad)" },
];

/** Proportions in one line, for a panel footer or a tile, with its own legend. */
export const WithLegend = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface p-3">
    <p className="mb-2 text-sm font-medium text-ink">991 sales on the books</p>
    <MiniStack parts={PARTS} height={8} />
    <ul className="mt-2 flex gap-3 text-xs text-muted">
      {PARTS.map((part) => (
        <li key={part.label} className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-[2px]" style={{ background: part.color }} />
          {part.label} <span className="font-mono tabular-nums text-ink">{part.value}</span>
        </li>
      ))}
    </ul>
  </div>
);

/** Without colours, the series palette. */
export const SeriesPalette = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface p-3">
    <p className="mb-2 text-sm font-medium text-ink">Stock by buyer that would take it</p>
    <MiniStack
      parts={[
        { label: "TG GET", value: 41 },
        { label: "TG-LioN", value: 27 },
        { label: "NewOne", value: 9 },
        { label: "no buyer", value: 3 },
      ]}
    />
  </div>
);
