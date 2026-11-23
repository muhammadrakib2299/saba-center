import assert from "node:assert/strict";
import { test } from "node:test";

import { pollUntilSettled, deviceSignInMessage } from "./deviceSignIn.ts";

const replies = (...xs) => { let i = 0; return async () => xs[Math.min(i++, xs.length - 1)]; };
const fast = { intervalMs: 1, timeoutMs: 1000, sleep: async () => {} };

test("settles completed when the app says so", async () => {
  const r = await pollUntilSettled(replies({status: "waiting", reason: null}, {status: "completed", reason: null}), "s", fast);
  assert.deepEqual(r, { outcome: "completed", reason: null });
});
test("a failure settles failed with its reason", async () => {
  const r = await pollUntilSettled(replies({status: "failed", reason: "denied"}), "s", fast);
  assert.deepEqual(r, { outcome: "failed", reason: "denied" });
});
test("unknown settles failed as expired", async () => {
  assert.equal((await pollUntilSettled(replies({status: "unknown", reason: null}), "s", fast)).reason, "expired");
});
test("gives up at the timeout", async () => {
  let t = 0;
  const r = await pollUntilSettled(replies({status: "waiting", reason: null}), "s",
    { intervalMs: 10, timeoutMs: 50, sleep: async (ms) => { t += ms; }, now: () => t });
  assert.equal(r.outcome, "timeout");
});
test("an abort settles cancelled and stops asking", async () => {
  const c = new AbortController(); let asked = 0;
  const status = async () => { asked++; if (asked === 2) c.abort(); return { status: "waiting", reason: null }; };
  const r = await pollUntilSettled(status, "s", { ...fast, signal: c.signal });
  assert.equal(r.outcome, "cancelled"); assert.equal(asked, 2);
});
test("each reason reads as words", () => {
  assert.equal(deviceSignInMessage("denied"), "Sign-in was declined in the browser.");
  assert.equal(deviceSignInMessage("password_first"), "The first sign-in on this PC uses your password.");
  assert.equal(deviceSignInMessage("unreachable"), "Saba MoBeLa could not be reached — check the connection, or use your password.");
  assert.equal(deviceSignInMessage("expired"), "That sign-in timed out. Try again.");
  const plain = "Sign-in did not finish. Try again, or use your password.";
  assert.equal(deviceSignInMessage(null), plain);
  assert.equal(deviceSignInMessage("failed"), plain);
  assert.equal(deviceSignInMessage("toString"), plain);
});
test("every word on the gate's closed list has words, never the key", () => {
  for (const r of ["denied","unreachable","expired","busy","suspended","wait","new_installation","password_first","vault_shut","switched_off","unknown_app","failed"]) {
    const m = deviceSignInMessage(r);
    assert.ok(m.length > 10, r);
    if (r.includes("_")) assert.ok(!m.includes(r), r);
  }
});
