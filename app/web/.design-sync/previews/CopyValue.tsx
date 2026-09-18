import { CopyValue, Row } from "tgsell-ui";

/** A value with a copy control that stays out of the way until the row is hovered. */
export const Identifiers = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Run">
      <CopyValue value="run_6f3a9c0e" />
    </Row>
    <Row label="Session file">
      <CopyValue value="998905550102.session" />
    </Row>
    <Row label="Datacentre">
      <CopyValue value="DC 2, Amsterdam" mono={false} />
    </Row>
  </div>
);
