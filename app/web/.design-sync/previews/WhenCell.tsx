import { Row, WhenCell } from "tgsell-ui";

const at = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();

/** The day, the clock, and how long ago: two sales twenty hours apart both read "1d ago",
 *  and a row cannot be matched against the buyer's chat without the clock. */
export const Sold = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Latest">
      <WhenCell value={at(0.4)} />
    </Row>
    <Row label="Yesterday">
      <WhenCell value={at(20)} />
    </Row>
    <Row label="Last week">
      <WhenCell value={at(24 * 6 + 3)} />
    </Row>
  </div>
);
