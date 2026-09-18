import { PageBody, Panel, Row } from "tgsell-ui";

/** A region that scrolls when its content genuinely grows. It is `flex-1`, so its parent is a
 *  flex column with a height. */
export const ScrollingContent = () => (
  <div className="flex flex-col border border-line" style={{ height: 300 }}>
    <PageBody>
      <Panel title="Buyer: TG GET" hint="bot, prices hourly">
        <Row label="Pays for">41 countries</Row>
        <Row label="Balance">$18.60</Row>
        <Row label="Verification window">1 hour</Row>
      </Panel>
      <Panel title="Buyer: TG-LioN" hint="channel, prices every minute" className="mt-3">
        <Row label="Pays for">67 countries</Row>
        <Row label="Balance">$4.12</Row>
        <Row label="Verification window">18 hours</Row>
        <Row label="Countries full">25, reopening at 07:08 UTC</Row>
      </Panel>
    </PageBody>
  </div>
);
