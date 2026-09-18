import { Kbd, Row } from "tgsell-ui";

export const InASentence = () => (
  <p className="text-sm text-muted">
    Press <Kbd>/</Kbd> to search, <Kbd>j</Kbd> and <Kbd>k</Kbd> to move through rows, and{" "}
    <Kbd>Enter</Kbd> to open one.
  </p>
);

export const ShortcutList = () => (
  <div className="max-w-xs rounded-[10px] border border-line bg-surface px-3 py-1">
    <Row label="Command palette">
      <Kbd>Ctrl</Kbd> <Kbd>K</Kbd>
    </Row>
    <Row label="Go to Inventory">
      <Kbd>g</Kbd> <Kbd>i</Kbd>
    </Row>
    <Row label="Close the drawer">
      <Kbd>Esc</Kbd>
    </Row>
  </div>
);
