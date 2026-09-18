import { CopyButton, Row } from "tgsell-ui";

/** Icon-only: confirms itself with a green tick for a moment after the click. */
export const IconOnly = () => (
  <div className="max-w-sm rounded-[7px] border border-line bg-surface px-3 py-1">
    <Row label="Number">
      <span className="inline-flex items-center gap-1 font-mono">
        +998 90 555 01 02
        <CopyButton value="+998905550102" label="Copy the full number" />
      </span>
    </Row>
    <Row label="Run">
      <span className="inline-flex items-center gap-1 font-mono">
        run 6f3a9c0e
        <CopyButton value="6f3a9c0e" label="Copy the run id" />
      </span>
    </Row>
  </div>
);

/** With children it becomes a labelled button, and reads "Copied" once used. */
export const Labelled = () => (
  <div className="flex items-center gap-2">
    <CopyButton value="+998905550102">Copy number</CopyButton>
    <CopyButton value="TG GET" size="md">
      Copy buyer name
    </CopyButton>
  </div>
);
