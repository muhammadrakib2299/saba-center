import { CountryCell, Pill, Row } from "tgsell-ui";

/** Label left, value right, a hairline between; the last row drops its rule. */
export const Facts = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Country">
      <CountryCell iso="DE" dial="+49" />
    </Row>
    <Row label="State">
      <Pill value="sellable" />
    </Row>
    <Row label="Best buyer">TG GET, $1.40</Row>
    <Row label="Registered">12 Sept 2026, adopted</Row>
    <Row label="Note">rebought from the same batch</Row>
  </div>
);
