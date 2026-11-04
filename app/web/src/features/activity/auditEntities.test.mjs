import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { AUDIT_ENTITIES } from "./auditEntities.ts";

/* The toolbar's entity select went because "the column filter does it" — but the column built
   its choices from the fifty rows on the page, so an entity not on that page (the vault, say)
   could not be chosen, while the filter itself runs on the server over every row. */

test("every entity type the backend writes is a choice", () => {
  assert.deepEqual(
    [...AUDIT_ENTITIES].sort(),
    ["account", "buyer", "import", "offer", "proxy", "run", "sale", "seller", "task", "vault"],
  );
});

test("the Entity column offers the fixed list, not the page's rows", () => {
  const source = readFileSync(new URL("./ActivityPage.tsx", import.meta.url), "utf8");
  const column = source.slice(source.indexOf('key: "entity_type"'), source.indexOf('key: "entity_type"') + 400);
  assert.match(column, /options:\s*\[\.\.\.AUDIT_ENTITIES\]/);
});
