import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { check, contrast, readSystemDark, readThemes, FOCUS_PAIRS, PAIRS } from "./check-contrast.mjs";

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

/** The hue of a `#rrggbb` colour in degrees, and how far it is from grey (0 to 1). */
function hueOf(hex) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255);
  const high = Math.max(r, g, b);
  const low = Math.min(r, g, b);
  const chroma = high - low;
  if (chroma === 0) return { hue: 0, chroma };
  const hue =
    high === r ? ((g - b) / chroma) % 6 : high === g ? (b - r) / chroma + 2 : (r - g) / chroma + 4;
  return { hue: (hue * 60 + 360) % 360, chroma };
}

test("a focused field is ringed in its own colour, never the error's red (the sign-in review's SI1)", () => {
  // The empty email field is focused when the window opens. Ringed in the accent, a red a few
  // degrees from the error's, it read as an error before anything was typed.
  for (const theme of ["light", "dark"]) {
    const tokens = readThemes(css())[theme];
    assert.ok(tokens.focus, `${theme} has --c-focus`);
    const { hue, chroma } = hueOf(tokens.focus);
    const red = hue < 40 || hue > 320;
    assert.ok(chroma < 0.15 || !red, `${theme}: --c-focus ${tokens.focus} is a red`);
    assert.notEqual(tokens.focus, tokens.bad);
    assert.notEqual(tokens.focus, tokens.accent);
  }
});

test("the focus ring stands out at 3:1 on every surface a field sits on", () => {
  assert.ok(FOCUS_PAIRS.length >= 4);
  assert.deepEqual(check(css()), []);
});
