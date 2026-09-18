import { Donut, Panel } from "tgsell-ui";

const STATE_COLOUR: Record<string, string> = {
  sellable: "var(--c-good)",
  "2FA": "var(--c-warn)",
  offered: "var(--c-accent)",
  unverified: "var(--c-neutral)",
  "set aside": "var(--c-bad)",
};

/** Parts of one whole, each in its state's own ink. Hovering a slice or a legend line reads it. */
export const StockByState = () => (
  <div className="bg-app p-3">
    <Panel title="Accounts by state">
      <Donut
        centerValue={80}
        centerLabel="accounts"
        colorFor={(point) => STATE_COLOUR[point.label] ?? "var(--c-neutral)"}
        onSlice={() => undefined}
        data={[
          { label: "sellable", value: 14 },
          { label: "2FA", value: 24 },
          { label: "offered", value: 3 },
          { label: "unverified", value: 3 },
          { label: "set aside", value: 36 },
        ]}
      />
    </Panel>
  </div>
);

/** Without colorFor the series palette is used, in order. */
export const SalesByBuyer = () => (
  <div className="bg-app p-3">
    <Panel title="Sales by buyer" hint="this month">
      <Donut
        size={112}
        thickness={13}
        centerValue={131}
        centerLabel="sales"
        data={[
          { label: "TG GET", value: 74 },
          { label: "TG-LioN", value: 49 },
          { label: "NewOne", value: 8 },
        ]}
      />
    </Panel>
  </div>
);
