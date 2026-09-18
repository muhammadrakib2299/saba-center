import { Bars, money, Panel } from "tgsell-ui";

const DAYS = [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18];
const SOLD = [22, 31, 0, 18, 44, 27, 35, 12, 0, 29, 41, 38, 20, 33];
const EARNED = [1390, 1954, 0, 1130, 2780, 1701, 2210, 755, 0, 1830, 2590, 2395, 1262, 2081];

/** A zero day still draws a baseline tick: a gap and a zero mean different things. */
export const SoldPerDay = () => (
  <div className="bg-app p-3">
    <Panel title="Accounts sold per day" hint="last 14 days">
      <Bars
        data={DAYS.map((day, index) => ({ label: String(day), value: SOLD[index], hint: `${day} Sept` }))}
        format={(value) => `${value} sold`}
      />
    </Panel>
  </div>
);

export const EarnedPerDay = () => (
  <div className="bg-app p-3">
    <Panel title="Quoted per day" hint="integer cents, formatted">
      <Bars
        data={DAYS.map((day, index) => ({ label: String(day), value: EARNED[index], hint: `${day} Sept` }))}
        format={money}
        color="var(--c-good)"
        height={130}
      />
    </Panel>
  </div>
);

export const Empty = () => (
  <div className="bg-app p-3">
    <Panel title="Accounts sold per day">
      <Bars data={[]} emptyLabel="No sales in this range" height={120} />
    </Panel>
  </div>
);
