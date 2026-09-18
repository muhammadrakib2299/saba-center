import { RelativeTime, Row } from "tgsell-ui";

const at = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

/** The largest unit that still reads as a number a person can hold; the exact time is the
 *  tooltip. A future time reads "in …". */
export const Ages = () => (
  <div className="max-w-sm rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Last price read">
      <RelativeTime value={at(0)} />
    </Row>
    <Row label="Imported">
      <RelativeTime value={at(47)} />
    </Row>
    <Row label="Registered">
      <RelativeTime value={at(60 * 30)} />
    </Row>
    <Row label="First sale">
      <RelativeTime value={at(60 * 24 * 40)} />
    </Row>
    <Row label="Next health check">
      <RelativeTime value={at(-13)} />
    </Row>
    <Row label="Last seen online">
      <RelativeTime value={null} />
    </Row>
  </div>
);
