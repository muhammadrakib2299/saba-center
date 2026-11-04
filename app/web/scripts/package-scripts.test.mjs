import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));

/** CI runs `npm test` through /bin/sh, where an unquoted `**` matches one folder and not many:
 *  the suite there ran 33 of its 62 tests. Quoted, the pattern reaches Node, which globs it. */
test("the test script hands its globs to node unexpanded", () => {
  const script = pkg.scripts.test;
  const globs = script.split(/\s+/).filter((part) => part.includes("*"));
  assert.ok(globs.length > 0, "the test script names its files by pattern");
  for (const glob of globs) {
    assert.match(glob, /^".*"$/, `${glob} is quoted so the shell leaves it alone`);
  }
});
