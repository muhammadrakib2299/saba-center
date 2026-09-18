import { Callout, PageFill, Panel, Row } from "tgsell-ui";

/** The default: a 12px gutter of the app's ground colour around panels. */
export const WithGutter = () => (
  <div className="flex flex-col border border-line" style={{ height: 240 }}>
    <PageFill>
      <Panel title="Safe mode">
        <Callout tone="good" compact>
          On. No account can be signed out, even for a confirmed sale.
        </Callout>
      </Panel>
    </PageFill>
  </div>
);

/** `flush` drops the gutter so one full-height panel meets the frame, as Inventory's table does. */
export const Flush = () => (
  <div className="flex flex-col border border-line" style={{ height: 240 }}>
    <PageFill flush>
      <Panel title="Accounts" hint="2,292 in the ledger" fill className="rounded-none border-0">
        <Row label="Active Stock">14</Row>
        <Row label="2FA Waiting">24</Row>
        <Row label="Sold">61</Row>
        <Row label="Set aside">2,193</Row>
      </Panel>
    </PageFill>
  </div>
);
