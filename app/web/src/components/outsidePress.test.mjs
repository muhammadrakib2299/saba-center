import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { outsidePress } from "./outsidePress.ts";

const backdrop = { name: "backdrop" };
const panel = { name: "panel" };
const on = (target) => ({ target, currentTarget: backdrop });

function opened() {
  let closed = 0;
  const began = { current: false };
  const press = outsidePress(began, () => {
    closed += 1;
  });
  return { press, closed: () => closed };
}

test("text chosen with the mouse, let go outside the panel, does not close it", () => {
  // The press begins on the text; the click that ends it is given to what holds both: the backdrop.
  const { press, closed } = opened();
  press.onPointerDown(on(panel));
  press.onClick(on(backdrop));
  assert.equal(closed(), 0);
});

test("a click that begins and ends outside closes it", () => {
  const { press, closed } = opened();
  press.onPointerDown(on(backdrop));
  press.onClick(on(backdrop));
  assert.equal(closed(), 1);
});

test("a press outside that is let go inside, and the click after it, close nothing", () => {
  const { press, closed } = opened();
  press.onPointerDown(on(backdrop));
  press.onClick(on(panel));
  press.onClick(on(backdrop));
  assert.equal(closed(), 0);
});

test("the side panel, the dialogs and the command palette all ask the same question", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  const ui = read("./ui.tsx");
  assert.equal(ui.match(/useOutsidePress\(/g)?.length, 3, "defined once, used by the dialog and the panel");
  assert.match(read("./command.tsx"), /useOutsidePress\(/);
  for (const text of [ui, read("./command.tsx")]) {
    assert.doesNotMatch(text, /scrim-in[^>]*onClick=\{(dismissible \? )?onClose/s);
  }
});
