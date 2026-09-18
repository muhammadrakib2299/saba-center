import { AreaLine, money, Panel } from "tgsell-ui";

const DAYS = Array.from({ length: 30 }, (_, index) => index + 20);
const QUOTED = [
  820, 1140, 960, 1430, 1210, 1680, 1520, 1390, 1760, 2010, 1880, 1650, 1920, 2240, 2080,
  1970, 2310, 2460, 2190, 2380, 2620, 2510, 2770, 2890, 2640, 2930, 3080, 2860, 3120, 3240,
];
const STOCK = [
  40, 38, 52, 49, 47, 61, 58, 55, 50, 44, 71, 66, 60, 57, 52,
  48, 45, 80, 74, 69, 63, 58, 52, 47, 43, 39, 35, 31, 27, 24,
];

export const QuotedOver30Days = () => (
  <div className="bg-app p-3">
    <Panel title="Quoted" hint="last 30 days">
      <AreaLine
        data={DAYS.map((day, index) => ({ label: String(((day - 1) % 31) + 1), value: QUOTED[index] }))}
        format={money}
      />
    </Panel>
  </div>
);

/** Any token pair: here the info ink with its flat tint. */
export const StockOnHand = () => (
  <div className="bg-app p-3">
    <Panel title="Active Stock on hand" hint="each day at midnight">
      <AreaLine
        data={DAYS.map((day, index) => ({ label: String(((day - 1) % 31) + 1), value: STOCK[index] }))}
        format={(value) => `${value} accounts`}
        color="var(--c-info)"
        fill="var(--c-info-soft)"
        height={130}
      />
    </Panel>
  </div>
);
