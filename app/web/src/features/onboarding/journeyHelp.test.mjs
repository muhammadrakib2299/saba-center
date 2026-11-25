import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// TSX, which `node --test` does not run: read the source, as the gate's tests do.
const frame = readFileSync(new URL("./JourneyFrame.tsx", import.meta.url), "utf8");
const help = frame.split("export function JourneyHelp(")[1].split("\nexport function ")[0];

test("the ? opens its help on a click, as a panel that Escape or a press elsewhere closes (SI6)", () => {
  // It was an icon button with a hover tip and no onClick: a press hid the tip, and nothing
  // else happened. `Dropdown` is the app's click-toggled panel; `menu={false}` makes it a dialog
  // that takes the focus, and its own dismissal closes it on Escape or a press outside.
  assert.match(help, /<Dropdown\b/);
  assert.match(help, /menu=\{false\}/);
  assert.match(help, /onClick=\{toggle\}/);
  assert.match(help, /aria-label|label="Help"/);
  assert.doesNotMatch(help, /title=\{tip\}/);
});
