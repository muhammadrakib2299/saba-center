/* The pill under a row of choices (`Segmented`), and when it glides (AF4).

   The *Change proxy…* dialog was photographed with its pill half over two choices. The choice was
   the dialog's own, made again as each of its two answers came in, and the pill slid after it. */

import assert from "node:assert/strict";
import { test } from "node:test";

import { nextThumb } from "./segmentThumb.ts";

const at = (left, width) => ({ left, width });

test("the first time, the pill is simply there", () => {
  assert.deepEqual(nextThumb(null, at(120, 90), false), { left: 120, width: 90, slides: false });
  assert.deepEqual(nextThumb(null, at(120, 90), true), { left: 120, width: 90, slides: false });
});

test("a person's press slides it", () => {
  const was = nextThumb(null, at(2, 90), false);
  assert.deepEqual(nextThumb(was, at(120, 80), true), { left: 120, width: 80, slides: true });
});

test("an answer that moves the choice, or widens a count, does not", () => {
  const was = { left: 2, width: 90, slides: true };
  assert.deepEqual(nextThumb(was, at(120, 80), false), { left: 120, width: 80, slides: false });
  assert.deepEqual(nextThumb(was, at(2, 97), false), { left: 2, width: 97, slides: false });
});

test("the same place is the same state, so nothing is drawn again and a slide is not cut short", () => {
  const was = { left: 2, width: 90, slides: true };
  assert.equal(nextThumb(was, at(2, 90), false), was);
});
