import { test } from "node:test";
import assert from "node:assert/strict";

import { writeClipboard } from "./clipboard.ts";

/* `useCopy` swallowed a refused or missing clipboard: over a LAN http:// origin
   `navigator.clipboard` is undefined, and a click on Copy did nothing and said nothing. The
   writer answers whether it wrote, so the button can say when it did not. */

test("no clipboard at all is a failure, not silence", async () => {
  assert.equal(await writeClipboard("x"), false);
});

test("a writer that refuses is a failure", async () => {
  assert.equal(await writeClipboard("x", () => Promise.reject(new Error("denied"))), false);
});

test("a writer that answers no is a failure", async () => {
  assert.equal(await writeClipboard("x", () => Promise.resolve(false)), false);
});

test("a writer that writes is a success", async () => {
  let written = "";
  const ok = await writeClipboard("+8801712345678", async (text) => {
    written = text;
    return true;
  });
  assert.equal(ok, true);
  assert.equal(written, "+8801712345678");
});
