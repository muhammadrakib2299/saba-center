import { Panel, Pill, Row, Split } from "tgsell-ui";

/** Two columns that each fill the height and scroll on their own; below 1024px they stack.
 *  Its parent needs a height. */
export const ListAndDetail = () => (
  <div className="bg-app p-3" style={{ height: 340 }}>
    <Split
      ratio="1fr 1.4fr"
      left={
        <Panel title="Buyers" fill>
          <Row label="TG GET">41 countries</Row>
          <Row label="TG-LioN">67 countries</Row>
          <Row label="NewOne">12 countries</Row>
        </Panel>
      }
      right={
        <Panel title="TG GET" hint="bot" fill>
          <Row label="State">
            <Pill kind="plain" value="live runs on" tone="good" size="sm" />
          </Row>
          <Row label="Best country">Germany, $1.40</Row>
          <Row label="Balance">$18.60</Row>
          <Row label="Verification window">1 hour</Row>
        </Panel>
      }
    />
  </div>
);
