import { Row, SourceCell } from "tgsell-ui";

/** How a sale reached the books, in the operator's words; the hover says what each means. */
export const Sources = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="A run or a hand sale">
      <SourceCell source="app" />
    </Row>
    <Row label="Recorded by hand">
      <SourceCell source="manual" />
    </Row>
    <Row label="Read back from the chat">
      <SourceCell source="buyer_history" />
    </Row>
    <Row label="Unknown">
      <SourceCell source={null} />
    </Row>
  </div>
);
