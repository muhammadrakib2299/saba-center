import { test } from "node:test";
import assert from "node:assert/strict";

import { preselectedProvider } from "./exitProviders.ts";

const row = (key, usable, is_default = false) => ({ key, usable, is_default });

/* *Change proxy → From a proxy account* (2026-11-09: "user can set default proxy account").
   With two usable proxy accounts the operator chooses, never the app (2026-10-20). A default the
   operator set on Connects → Proxy is that choice, made in advance. */
test("two usable proxy accounts open on the operator's default", () => {
  assert.equal(preselectedProvider([row("nodemaven", true), row("kookeey", true, true)], null), "kookeey");
});

test("two usable and no default: nothing is chosen for the operator", () => {
  assert.equal(preselectedProvider([row("nodemaven", true), row("kookeey", true)], null), null);
});

test("one usable is the one, whichever is the default", () => {
  assert.equal(preselectedProvider([row("nodemaven", true), row("kookeey", false, true)], null), "nodemaven");
  assert.equal(preselectedProvider([row("nodemaven", false), row("kookeey", false, true)], null), null);
});

test("the operator's own pick outranks the default", () => {
  assert.equal(preselectedProvider([row("nodemaven", true), row("kookeey", true, true)], "nodemaven"), "nodemaven");
});
