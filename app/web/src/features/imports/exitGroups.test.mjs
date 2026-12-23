import assert from "node:assert/strict";
import { test } from "node:test";

import { exitGroups } from "./exitGroups.ts";

/* The health scan answers with one row for all the exits alike at an endpoint (D264): 40,000
   credentials at one `host:port` are one row saying `credentials: 40000`, where there were
   40,000 rows. The page counted *rows* as credentials, so it would have read that as one. */

const row = (over = {}) => ({
  id: 1,
  host: "gate.example.net",
  port: 1000,
  kind: "socks5",
  health: "ok",
  last_check_at: null,
  accounts: 1,
  countries: [],
  code: null,
  detail: "",
  ...over,
});

test("a row stands for as many credentials as it says", () => {
  const [group] = exitGroups([
    row({ health: "ok", accounts: 30000, credentials: 30000, countries: ["us"] }),
    row({ id: 2, health: "dead", accounts: 9000, credentials: 9000, code: "refused", detail: "refused", countries: ["gb"] }),
    row({ id: 3, health: "unknown", accounts: 1000, credentials: 1000 }),
  ]);
  assert.equal(group.label, "gate.example.net:1000");
  assert.equal(group.accounts, 40000);
  assert.equal(group.credentials, 40000);
  assert.equal(group.failingCount, 9000);
  assert.equal(group.uncheckedCount, 1000);
  assert.equal(group.health, "dead", "the worst health wins the dot");
  assert.deepEqual(group.countries, ["gb", "us"]);
  assert.equal(group.reason, "refused");
  assert.equal(group.said, "9,000 of 40,000 failing");
});

test("an answer from before the count reads a row as one credential", () => {
  const [group] = exitGroups([row(), row({ id: 2 }), row({ id: 3, health: "dead", code: "auth_failed", detail: "407" })]);
  assert.equal(group.credentials, 3);
  assert.equal(group.failingCount, 1);
  assert.equal(group.said, "1 of 3 failing");
  assert.equal(group.authFailed, true);
});

test("what an endpoint says of itself", () => {
  assert.equal(exitGroups([row({ credentials: 5, accounts: 5 })])[0].said, "reachable");
  assert.equal(exitGroups([row({ health: "unknown", credentials: 5 })])[0].said, "not dialled yet");
  assert.equal(exitGroups([row({ health: "dead", credentials: 5 })])[0].said, "all rejected");
  assert.equal(exitGroups([row({ health: "degraded", credentials: 5 }), row({ id: 2, health: "unknown" })])[0].said, "5 of 6 failing");
});

test("each endpoint is a group of its own, in the order it came", () => {
  const groups = exitGroups([row(), row({ id: 2, host: "other.example.net" }), row({ id: 3 })]);
  assert.deepEqual(groups.map((group) => [group.label, group.credentials]), [
    ["gate.example.net:1000", 2],
    ["other.example.net:1000", 1],
  ]);
});
