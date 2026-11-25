import assert from "node:assert/strict";
import { test } from "node:test";

import { BUTTON_VARIANTS, buttonLook } from "./buttonLook.ts";

/* A button that cannot be pressed looks it, in both themes (the vault review's A2, photo 4).
   It was the variant at 45% opacity: over the dark canvas the accent bar came out a filled
   brick-orange bar with its label at about 2:1, which reads as a button to press, not as one
   that cannot be. And opacity takes text off the contrast table (styles.css). */

const VARIANTS = Object.keys(BUTTON_VARIANTS);

test("a filled button that cannot be pressed goes flat grey, with nothing of its colour left", () => {
  for (const variant of ["primary", "danger"]) {
    const off = buttonLook(variant, { off: true });
    assert.match(off, /\bbg-sunken\b/, variant);
    assert.match(off, /\btext-faint\b/, variant);
    assert.doesNotMatch(off, /\bbg-(accent|bad)\b/, variant);
    assert.doesNotMatch(off, /\btext-(accent|bad)-ink\b/, variant);
  }
});

test("every button that cannot be pressed draws its label in faint, and none hovers", () => {
  for (const variant of VARIANTS) {
    const off = buttonLook(variant, { off: true });
    // Faint is on the contrast table on every surface (scripts/check-contrast.mjs).
    assert.match(off, /\btext-faint\b/, variant);
    assert.doesNotMatch(off, /\bhover:/, variant);
  }
});

test("one that cannot be pressed is not dimmed with opacity, and the stylesheet's dim is undone", () => {
  for (const variant of VARIANTS) {
    const off = buttonLook(variant, { off: true });
    assert.doesNotMatch(off, /\bopacity-(?!100\b)\d+/, variant);
    // `button[aria-disabled="true"]` dims every other button (styles.css); a utility wins over it.
    assert.match(off, /\bopacity-100\b/, variant);
  }
});

test("a busy button keeps its look, and a pressed toggle its tint, until it cannot be pressed", () => {
  // `loading` is not `off`: a spinner on the button the person just pressed.
  for (const variant of VARIANTS) assert.equal(buttonLook(variant, {}), BUTTON_VARIANTS[variant]);
  assert.match(buttonLook("secondary", { active: true }), /\bbg-accent-soft\b/);
  assert.equal(buttonLook("secondary", { active: true, off: true }), buttonLook("secondary", { off: true }));
});
