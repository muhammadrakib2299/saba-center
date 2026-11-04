import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { FROZEN_BANNER, FROZEN_STATUS } from "./frozenCopy.ts";

/* "Recheck before releasing" read as an instruction: recheck, then release. A passing session
   check does not show Telegram lifted the freeze, and a frozen account released on one goes to
   Active Stock, is offered, and is refused. */

test("the frozen lines say a recheck does not lift the freeze", () => {
  for (const line of [FROZEN_BANNER, FROZEN_STATUS]) {
    assert.match(line, /recheck does not lift/i, line);
  }
});

test("the banner and the drawer use the shared lines, not their own", () => {
  for (const file of ["InventoryPage.tsx", "AccountDrawer.tsx"]) {
    const source = readFileSync(new URL(`./${file}`, import.meta.url), "utf8");
    assert.doesNotMatch(source, /recheck (the session )?before releasing/i, file);
  }
});
