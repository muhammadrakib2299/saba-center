import assert from "node:assert/strict";
import { test } from "node:test";

import { splitNav } from "./navSplit.ts";

const groups = [
  { label: "Trade", items: [{ to: "/dashboard" }, { to: "/inventory" }] },
  {
    label: "System",
    items: [{ to: "/imports" }, { to: "/users" }, { to: "/settings", bottom: true }, { to: "/activity", bottom: true }],
  },
];

test("the items marked bottom leave their group and keep their order", () => {
  const { main, bottom } = splitNav(groups);
  assert.deepEqual(bottom.map((item) => item.to), ["/settings", "/activity"]);
  assert.deepEqual(main[1].items.map((item) => item.to), ["/imports", "/users"]);
  assert.equal(main[0].items.length, 2);
});

test("a group left empty is not drawn", () => {
  const { main } = splitNav([{ label: "Only", items: [{ to: "/settings", bottom: true }] }]);
  assert.equal(main.length, 0);
});
