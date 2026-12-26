/*
 * Page zoom on the keyboard, the window's own since it has no menu (`zoom.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped, by the tag build and by the
 * release gate. `main.test.cjs` holds that every page the window makes is given it.
 */
const assert = require("node:assert/strict");
const test = require("node:test");

const { LARGEST, SMALLEST, STEP, zoomFor } = require("./zoom.cjs");

/** A key pressed with Ctrl, as Electron's `before-input-event` gives it. */
function ctrl(key, more = {}) {
  return { type: "keyDown", key, code: "", control: true, alt: false, meta: false, shift: false, ...more };
}

test("Ctrl+Plus and Ctrl+Minus zoom by half a level, as the menu's roles did", () => {
  assert.equal(STEP, 0.5);
  assert.equal(zoomFor(ctrl("="), 0), 0.5);
  assert.equal(zoomFor(ctrl("+", { shift: true }), 0.5), 1);
  assert.equal(zoomFor(ctrl("-"), 0), -0.5);
  assert.equal(zoomFor(ctrl("_", { shift: true }), -0.5), -1);
});

test("the number pad's plus and minus do the same", () => {
  assert.equal(zoomFor(ctrl("+", { code: "NumpadAdd" }), 1), 1.5);
  assert.equal(zoomFor(ctrl("-", { code: "NumpadSubtract" }), 1), 0.5);
});

test("Ctrl+0 is the size the page was made for, from the 0 above the letters or the number pad", () => {
  assert.equal(zoomFor(ctrl("0", { code: "Digit0" }), 3), 0);
  assert.equal(zoomFor(ctrl("0", { code: "Numpad0" }), -2), 0);
  // NumLock off, that key is Insert, and Ctrl+Insert is Copy: the page's, not the zoom's.
  assert.equal(zoomFor(ctrl("Insert", { code: "Numpad0" }), 2), null);
  // A layout that types another character on that key, as French does.
  assert.equal(zoomFor(ctrl("à", { code: "Digit0" }), 1.5), 0);
});

test("within Chromium's limits, a quarter of the size to five times it", () => {
  assert.ok(Math.abs(1.2 ** SMALLEST - 0.25) < 1e-9);
  assert.ok(Math.abs(1.2 ** LARGEST - 5) < 1e-9);
  assert.equal(zoomFor(ctrl("="), LARGEST), LARGEST);
  assert.equal(zoomFor(ctrl("="), LARGEST - 0.1), LARGEST);
  assert.equal(zoomFor(ctrl("-"), SMALLEST), SMALLEST);
  assert.equal(zoomFor(ctrl("-"), SMALLEST + 0.1), SMALLEST);
  // And back again from either end.
  assert.equal(zoomFor(ctrl("-"), LARGEST), LARGEST - STEP);
  assert.equal(zoomFor(ctrl("0", { code: "Digit0" }), SMALLEST), 0);
});

test("any other key, a key let go, or the keys without Ctrl alone, is not the window's", () => {
  for (const input of [
    // What the page and its fields use.
    ctrl("c"),
    ctrl("v"),
    ctrl("k"),
    ctrl("b"),
    ctrl("1", { code: "Digit1" }),
    // What the menu had and the window does not: Reload, the developer tools.
    ctrl("r"),
    ctrl("I", { shift: true }),
    // The zoom keys let go, or pressed without Ctrl, or with Alt (AltGr is Ctrl and Alt on
    // Windows, and types characters), or with the Windows key.
    ctrl("=", { type: "keyUp" }),
    ctrl("=", { control: false }),
    ctrl("-", { control: false }),
    ctrl("0", { control: false, code: "Digit0" }),
    ctrl("=", { alt: true }),
    ctrl("0", { alt: true, code: "Digit0" }),
    ctrl("-", { meta: true }),
  ]) {
    assert.equal(zoomFor(input, 1), null, JSON.stringify(input));
  }
});
