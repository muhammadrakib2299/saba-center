import { Grid, Icon, ICON, money, Sparkline, Stat } from "tgsell-ui";

/** A tile is a ledger entry: the caption in mono capitals, the figure in the mono at display
 *  size, and what the figure is made of underneath. */
export const Tiles = () => (
  <div className="bg-app p-3">
    <Grid cols={2}>
      <Stat
        label="Ready to sell"
        value="5"
        tone="good"
        icon={<Icon.Inventory size={14} {...ICON} />}
        breakdown={[
          { label: "Germany", value: 2 },
          { label: "Uzbekistan", value: 2 },
          { label: "Venezuela", value: 1 },
        ]}
      />
      <Stat
        label="Sold today"
        value={money(1240)}
        delta={{ value: 18, label: "against yesterday" }}
        sub="20 accounts to 3 buyers"
        chart={<Sparkline values={[310, 520, 260, 640, 880, 410, 1240]} />}
      />
      <Stat
        label="2FA waiting"
        value="24"
        tone="warn"
        icon={<Icon.Clock size={14} {...ICON} />}
        sub="Next reset is due in 2d 4h"
        onClick={() => undefined}
      />
      <Stat
        label="Unpaid"
        value={money(3080)}
        tone="bad"
        breakdown={[
          { label: "Past the buyer's window", value: money(620), tone: "bad" },
          { label: "Inside the window", value: money(2460), tone: "warn" },
        ]}
      />
    </Grid>
  </div>
);

export const Loading = () => (
  <div className="bg-app p-3" style={{ maxWidth: 280 }}>
    <Stat label="Buyer balance" value="" loading />
  </div>
);
