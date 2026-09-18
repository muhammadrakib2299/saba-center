import { money, NotStated, Row } from "tgsell-ui";

/** A buyer confirmed without naming an amount: the price is unknown, not zero. */
export const InAPriceColumn = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Quoted">
      <span className="tabular-nums">{money(140)}</span>
    </Row>
    <Row label="Paid">
      <NotStated />
    </Row>
  </div>
);
