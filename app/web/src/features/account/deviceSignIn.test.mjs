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
  assert.equal(
    deviceSignInMessage("denied"),
    "Sign-in was declined in the browser, or this account is not switched on for Saba Center.",
  );
  assert.equal(deviceSignInMessage("password_first"), "The first sign-in on this PC uses your password.");
  assert.equal(deviceSignInMessage("unreachable"), "Saba MoBeLa could not be reached — check the connection, or use your password.");
  assert.equal(deviceSignInMessage("expired"), "That sign-in timed out. Try again.");
  const plain = "Sign-in did not finish. Try again, or use your password.";
  assert.equal(deviceSignInMessage(null), plain);
  assert.equal(deviceSignInMessage("failed"), plain);
  assert.equal(deviceSignInMessage("toString"), plain);
});
test("a PC the website revoked is told it was set up anew, and that the form signs it in (SI5)", () => {
  const m = deviceSignInMessage("revoked");
  assert.match(m, /revoked/);
  assert.match(m, /new computer/);
  assert.match(m, /password and code/);
});
test("every word on the gate's closed list has words, never the key", () => {
  for (const r of ["denied","unreachable","expired","busy","suspended","wait","new_installation","password_first","vault_shut","switched_off","unknown_app","revoked","failed"]) {
    const m = deviceSignInMessage(r);
    assert.ok(m.length > 10, r);
    if (r.includes("_")) assert.ok(!m.includes(r), r);
  }
});

import { runDeviceSignIn } from "./deviceSignIn.ts";

const run = (over = {}, opts = {}) => {
  const calls = [];
  const steps = {
    start: async () => { calls.push("start"); return { state: "s", authorize_url: "https://x" }; },
    open: () => calls.push("open"),
    status: async () => { calls.push("status"); return { status: "completed", reason: null }; },
    claim: async () => { calls.push("claim"); return { authenticated: true }; },
    signOut: async () => { calls.push("signOut"); },
    cancel: async () => { calls.push("cancel"); },
    onWaiting: () => calls.push("waiting"),
    onClaiming: () => calls.push("claiming"),
    ...over,
  };
  const controller = new AbortController();
  return { calls, controller, go: () => runDeviceSignIn(steps, { ...fast, signal: controller.signal, ...opts }) };
};

test("a finished browser sign-in is claimed and returned", async () => {
  const t = run();
  const r = await t.go();
  assert.equal(r.outcome, "signed-in");
  assert.deepEqual(t.calls, ["start", "open", "waiting", "status", "claiming", "claim"]);
});
test("aborted while start is in flight: no open, no poll", async () => {
  const t = run({ start: async () => { t.calls.push("start"); t.controller.abort(); return { state: "s", authorize_url: "https://x" }; } });
  const r = await t.go();
  assert.equal(r.outcome, "cancelled");
  assert.deepEqual(t.calls, ["start"]);
});
test("aborted before the claim: no claim", async () => {
  const t = run({ status: async () => { t.calls.push("status"); t.controller.abort(); return { status: "completed", reason: null }; } });
  const r = await t.go();
  assert.equal(r.outcome, "cancelled");
  assert.ok(!t.calls.includes("claim"));
});
test("aborted during the claim: the session it made is ended", async () => {
  const t = run({ claim: async () => { t.calls.push("claim"); t.controller.abort(); return { authenticated: true }; } });
  const r = await t.go();
  assert.equal(r.outcome, "cancelled");
  assert.deepEqual(t.calls.slice(-2), ["claim", "signOut"]);
});
test("a failure is reported with the stage it happened at", async () => {
  const t = run({ start: async () => { throw new Error("boom"); } });
  const r = await t.go();
  assert.equal(r.outcome, "error"); assert.equal(r.stage, "start");
  const u = run({ claim: async () => { throw new Error("no"); } });
  assert.equal((await u.go()).stage, "claim");
});
test("a failed poll settles failed with its reason", async () => {
  const t = run({ status: async () => ({ status: "failed", reason: "denied" }) });
  assert.deepEqual(await t.go(), { outcome: "failed", reason: "denied" });
});

// D218: a window that gives up tells the server, so a late Allow in the browser opens nothing.
test("cancelling a sign-in that was started tells the server", async () => {
  const t = run({
    status: async () => {
      t.controller.abort();
      return { status: "waiting", reason: null };
    },
  });
  const r = await t.go();
  assert.equal(r.outcome, "cancelled");
  assert.ok(t.calls.includes("cancel"));
  assert.ok(!t.calls.includes("claim"));
});

test("a sign-in that timed out is cancelled at the server too", async () => {
  const t = run({ status: async () => ({ status: "waiting", reason: null }) }, { timeoutMs: 5 });
  const r = await t.go();
  assert.equal(r.outcome, "timeout");
  assert.ok(t.calls.includes("cancel"));
});

test("a finished or failed sign-in is not cancelled", async () => {
  const done = run();
  await done.go();
  assert.ok(!done.calls.includes("cancel"));
  const failed = run({ status: async () => ({ status: "failed", reason: "denied" }) });
  await failed.go();
  assert.ok(!failed.calls.includes("cancel"));
});
