import { Panel, PriceChart } from "tgsell-ui";

const HOUR = 3_600_000;
const END = Date.UTC(2026, 8, 18, 12, 0, 0);
const START = END - 7 * 24 * HOUR;

/** Steps: a price holds until the buyer names another. [hours from the start, cents]. */
const steps = (moves: [number, number][]) => moves.map(([hours, value]) => ({ t: START + hours * HOUR, value }));

/** The one canvas chart: a price scale on the right, a crosshair that reads every line,
 *  wheel-zoom and drag-pan. It reads the theme's tokens at mount. */
export const GermanyThisWeek = () => (
  <div className="bg-app p-3">
    <Panel title="Germany" hint="price per account, last 7 days" bodyClassName="p-2">
      <PriceChart
        height={260}
        from={START}
        to={END}
        fitKey="DE-7d"
        series={[
          {
            key: "tgget",
            label: "TG GET",
            color: "var(--c-accent)",
            points: steps([[0, 125], [30, 130], [52, 135], [90, 130], [118, 140], [168, 140]]),
          },
          {
            key: "lion",
            label: "TG-LioN",
            color: "var(--c-good)",
            points: steps([[0, 110], [20, 115], [70, 125], [100, 120], [140, 125], [168, 125]]),
          },
        ]}
      />
    </Panel>
  </div>
);
