import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { check, contrast, readSystemDark, readThemes, PAIRS } from "./check-contrast.mjs";

const css = () => readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");

test("contrast of black on white is 21", () => {
  assert.equal(Math.round(contrast("#000000", "#ffffff")), 21);
});

test("contrast is symmetric and 1 for equal colours", () => {
  assert.equal(contrast("#2563EB", "#2563EB"), 1);
  assert.equal(contrast("#2563EB", "#ffffff"), contrast("#ffffff", "#2563EB"));
});

test("readThemes finds the light and dark blocks", () => {
  const themes = readThemes(css());
  assert.equal(themes.light.accent, "#C9230A");
  assert.equal(themes.dark.accent, "#F26A52");
});

test("every pair passes 4.5 in both themes", () => {
  assert.deepEqual(check(css()), []);
  assert.equal(PAIRS.length, 52);
});

test("the system-dark block repeats the dark values", () => {
  const text = css();
  assert.deepEqual(readSystemDark(text), readThemes(text).dark);
});
