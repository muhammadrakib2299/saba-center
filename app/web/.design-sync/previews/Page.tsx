import { Button, Footer, Grid, Icon, ICON, Page, PageFill, PageHeader, Panel, Row, Stat } from "tgsell-ui";

/** A whole screen: the header, one region that fills and scrolls, the status strip. `Page` is
 *  `h-full`, so it needs a parent with a height; the app's shell gives it the window. */
export const Screen = () => (
  <div className="overflow-hidden border border-line" style={{ height: 460 }}>
    <Page>
      <PageHeader
        title="Inventory"
        actions={
          <>
            <Button size="sm" variant="ghost">
              <Icon.Export size={12} {...ICON} />
              Export
            </Button>
            <Button size="sm" variant="primary">
              <Icon.Sell size={12} {...ICON} />
              Sell selected
            </Button>
          </>
        }
      />
      <PageFill>
        <Grid cols={4}>
          <Stat label="Ready to sell" value="5" tone="good" sub="of 14 in active stock" />
          <Stat label="2FA waiting" value="24" tone="warn" sub="next reset due in 2d 4h" />
          <Stat label="Sold today" value="$12.40" sub="20 accounts, 3 buyers" />
          <Stat label="Set aside" value="36" sub="dead or banned at import" />
        </Grid>
        <Panel title="Why the rest are blocked" className="mt-3">
          <Row label="No buyer wants the country">3</Row>
          <Row label="Someone else is still signed in">1</Row>
        </Panel>
      </PageFill>
      <Footer left={<span>5 ready to sell, 4 blocked</span>} right={<span>prices 4 min old</span>} />
    </Page>
  </div>
);
