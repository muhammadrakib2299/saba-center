import assert from "node:assert/strict";
import { test } from "node:test";

import { stepState } from "./stepperState.ts";

test("states", () => {
  assert.equal(stepState(0, 2), "done");
  assert.equal(stepState(1, 2), "done");
  assert.equal(stepState(2, 2), "active");
  assert.equal(stepState(3, 2), "todo");
});
