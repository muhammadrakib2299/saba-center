import { test } from "node:test";
import assert from "node:assert/strict";

import { stopReasonWords } from "./readiness.ts";

/* A run stopped after two numbers in a row were handed over with no receipt (D135, the
   owner's decision of 2026-11-18). The console and the runs board say why in the operator's
   words, not the column's: without its own line this read "handovers unconfirmed". */

test("two unconfirmed hand-overs are said in words", () => {
  assert.equal(
    stopReasonWords("handovers_unconfirmed"),
    "stopped — two numbers in a row were handed over with no receipt from the buyer; " +
      "no more are handed over unconfirmed",
  );
});

test("a run that ran to the end says nothing", () => {
  assert.equal(stopReasonWords("completed"), null);
});
