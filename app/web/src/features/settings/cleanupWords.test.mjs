import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { CLEANUP_DECISION, megabytes, runWords } from "./cleanupWords.ts";

/* The weekly clean-up of sold accounts had five routes and no screen (5c-3). Its decisions are
   the server's keys; a person reads words. */

test("every decision the server writes has words", () => {
  const source = readFileSync(new URL("../../../../server/services/cleanup.py", import.meta.url), "utf8");
  const written = [...new Set([...source.matchAll(/decision="([a-z_]+)"/g)].map((match) => match[1]))];
  assert.ok(written.length >= 6, "cleanup.py is not being read");
  for (const decision of written) {
    assert.ok(CLEANUP_DECISION[decision], `the clean-up's ${decision} has no words`);
    assert.doesNotMatch(CLEANUP_DECISION[decision], /_/);
  }
});

test("a preview says what it would do; a run says what it did", () => {
  const run = { accounts_scanned: 12, accounts_eligible: 5, accounts_cleaned: 4, accounts_failed: 0 };
  assert.equal(runWords({ ...run, dry_run: true }), "5 would be cleaned, of 12 sold accounts");
  assert.equal(runWords({ ...run, dry_run: false }), "4 cleaned, of 12 sold accounts");
});

test("a failure is said, and one account is one account", () => {
  assert.equal(
    runWords({ dry_run: false, accounts_scanned: 1, accounts_eligible: 1, accounts_cleaned: 0, accounts_failed: 1 }),
    "0 cleaned, of 1 sold account · 1 failed",
  );
});

test("bytes are megabytes a person can compare", () => {
  assert.equal(megabytes(0), "0 MB");
  assert.equal(megabytes(50_000), "<0.1 MB");
  assert.equal(megabytes(1024 * 1024 * 2.5), "2.5 MB");
  assert.equal(megabytes(1024 * 1024 * 340), "340 MB");
});
