import assert from "node:assert/strict";
import { test } from "node:test";

import { RELEASE_NOTES, whatsNew } from "./whatsNew.ts";

test("the version this app is has its notes written down", async () => {
  const { readFileSync } = await import("node:fs");
  const version = JSON.parse(
    readFileSync(new URL("../../../../../desktop/package.json", import.meta.url), "utf8"),
  ).version;
  assert.ok(RELEASE_NOTES[version]?.length, `RELEASE_NOTES has no lines for ${version}`);
});

test("an update says every version it passed, newest first, and none before", () => {
  const said = whatsNew("0.2.4", "0.2.3");
  assert.equal(said.title, "Updated from 0.2.3 to 0.2.4");
  assert.deepEqual(said.items, [...RELEASE_NOTES["0.2.4"]]);
});

test("not knowing the version it came from says this version's notes alone", () => {
  const said = whatsNew("0.2.4", null);
  assert.equal(said.title, "Updated to 0.2.4");
  assert.deepEqual(said.items, [...RELEASE_NOTES["0.2.4"]]);
});

test("a version with no notes is said by its title alone", () => {
  const said = whatsNew("9.9.9", "9.9.8");
  assert.deepEqual(said.items, []);
  assert.equal(said.title, "Updated from 9.9.8 to 9.9.9");
});
