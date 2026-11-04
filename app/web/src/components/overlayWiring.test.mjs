import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

/* The overlay stack only works if every overlay is on it. The command palette and the tour kept
   their own window Escape listeners: the shared listener ran first, saw a drawer on top (the
   palette was not on the stack), closed the drawer — on the hand-sale drawer, cancelling the
   reservation — and left the palette open. These read the source because the components are
   TSX, which `node --test` does not run. */

const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");

for (const name of ["command.tsx", "tour.tsx"]) {
  test(`${name} registers on the overlay stack`, () => {
    assert.match(read(name), /useOverlayLayer\(/, `${name} calls useOverlayLayer`);
  });

  test(`${name} leaves Escape to the stack`, () => {
    assert.doesNotMatch(read(name), /key === "Escape"/, `${name} has no Escape branch of its own`);
  });
}
