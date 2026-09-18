import { Row, SaidCell } from "tgsell-ui";

/** The buyer's own sentence in one word on top, how the sale reached the books underneath.
 *  Deliberately uncoloured: the Verified column beside it already carries the state. */
export const BuyerWords = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Receipt">
      <SaidCell said="Account received, verification in progress" source="app" />
    </Row>
    <Row label="Credit">
      <SaidCell said="The account has been verified. $1.40 credited to your balance." source="app" />
    </Row>
    <Row label="Refusal">
      <SaidCell said="Account rejected due to spam +998 90 ••• •• 02" source="buyer_history" />
    </Row>
    <Row label="Recorded by hand">
      <SaidCell said={null} source="manual" />
    </Row>
  </div>
);
