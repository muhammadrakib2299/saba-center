import { Flag, HBars, money, Panel } from "tgsell-ui";

/** Ranked categories, read left to right. `leading` draws a flag before each label. */
export const StockByCountry = () => (
  <div className="bg-app p-3">
    <Panel title="Active Stock by country">
      <HBars
        labelWidth={110}
        leading={(point) => <Flag iso={point.id} size={16} />}
        format={(value) => String(value)}
        data={[
          { id: "UZ", label: "Uzbekistan", value: 41 },
          { id: "VE", label: "Venezuela", value: 27 },
          { id: "DE", label: "Germany", value: 14 },
          { id: "BR", label: "Brazil", value: 9 },
          { id: "GB", label: "United Kingdom", value: 3 },
        ]}
      />
    </Panel>
  </div>
);

/** `display` replaces the printed figure where a zero means unknown rather than nothing;
 *  `onBar` makes each row a button. */
export const BestPriceByCountry = () => (
  <div className="bg-app p-3">
    <Panel title="Best price by country" hint="today">
      <HBars
        labelWidth={110}
        format={money}
        colorFor={() => "var(--c-accent)"}
        onBar={() => undefined}
        data={[
          { id: "DE", label: "Germany", value: 140 },
          { id: "GB", label: "United Kingdom", value: 90 },
          { id: "VE", label: "Venezuela", value: 62 },
          { id: "UZ", label: "Uzbekistan", value: 55 },
          { id: "FJ", label: "Fiji", value: 0, display: "no buyer" },
        ]}
      />
    </Panel>
  </div>
);
