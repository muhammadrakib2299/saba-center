import { Grid, Panel, Row, Stat } from "tgsell-ui";

/** `cols` is responsive: 4 is two columns below 1024px and four above. */
export const StatRow = () => (
  <div className="bg-app p-3">
    <Grid cols={4}>
      <Stat label="Sellable" value="14" tone="good" />
      <Stat label="Offered" value="3" tone="accent" />
      <Stat label="2FA waiting" value="24" tone="warn" />
      <Stat label="Sold" value="61" />
    </Grid>
  </div>
);

export const TwoPanels = () => (
  <div className="bg-app p-3">
    <Grid cols={2}>
      <Panel title="Today">
        <Row label="Sold">20 accounts</Row>
        <Row label="Quoted">$12.40</Row>
      </Panel>
      <Panel title="This week">
        <Row label="Sold">131 accounts</Row>
        <Row label="Quoted">$84.05</Row>
      </Panel>
    </Grid>
  </div>
);
