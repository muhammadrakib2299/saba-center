import assert from "node:assert/strict";
import { test } from "node:test";

import { setupState, waitsForSetup } from "./setupGate.ts";

const step = (key, done) => ({ key, done, count: done ? 1 : 0, to: "/" });
const onboarding = (telegram, proxy, setupDoneAt = null) => ({
  steps: [
    step("seller", telegram),
    step("proxy", proxy),
    step("import", false),
    step("verify", false),
    step("prices", false),
    step("live", false),
  ],
  complete: false,
  telegram_fake: false,
  setup_done_at: setupDoneAt,
});

test("setup is done when the Telegram account and the proxy account are both connected", () => {
  assert.deepEqual(setupState(onboarding(false, false)), { telegram: false, proxy: false, done: false });
  assert.deepEqual(setupState(onboarding(true, false)), { telegram: true, proxy: false, done: false });
  assert.deepEqual(setupState(onboarding(true, true)), { telegram: true, proxy: true, done: true });
  // The rest of the checklist — import, verify, prices, live — does not hold the app shut.
  assert.equal(setupState(onboarding(true, true)).done, true);
});

test("once setup was finished here, a lost connection does not shut the app again (D238)", () => {
  // The only Telegram account signed out at Telegram's end, or disconnected on Connects, half a
  // day after setup: the app stays open, and each step still says what is true now.
  const finished = "2026-11-25T08:00:00.000Z";
  assert.deepEqual(setupState(onboarding(false, true, finished)), { telegram: false, proxy: true, done: true });
  assert.deepEqual(setupState(onboarding(true, false, finished)), { telegram: true, proxy: false, done: true });
  assert.deepEqual(setupState(onboarding(false, false, finished)), { telegram: false, proxy: false, done: true });
  // An answer from a server that does not send the field yet is read as never finished.
  const older = onboarding(true, false);
  delete older.setup_done_at;
  assert.equal(setupState(older).done, false);
});

test("while the answer is not in yet there is no state — the shell does not guess", () => {
  assert.equal(setupState(undefined), null);
  assert.equal(setupState(undefined, true), null);
});

test("on a server neither connection holds anything shut — they are optional there (D197)", () => {
  // The owner, 2026-11-20: Telegram is not to be mandatory on center.sabamobela.com.
  assert.deepEqual(setupState(onboarding(false, false), true), { telegram: false, proxy: false, done: true });
  // What is connected is still reported as it is, for the checklist.
  assert.deepEqual(setupState(onboarding(true, false), true), { telegram: true, proxy: false, done: true });
  // On a PC nothing changes: the guided setup still comes first.
  assert.equal(setupState(onboarding(false, true), false).done, false);
  assert.equal(setupState(onboarding(false, true)).done, false);
});

test("a failed read keeps the app waiting on a PC, not open (S11)", () => {
  const pc = { onAServer: false, mustChangePassword: false };
  // The read failed and nothing has answered: wait, rather than draw every page unguarded.
  assert.equal(waitsForSetup(null, pc), true);
  // An answer, either way, is acted on.
  assert.equal(waitsForSetup(setupState(onboarding(false, false)), pc), false);
  assert.equal(waitsForSetup(setupState(onboarding(true, true)), pc), false);
  // On a server the setup holds nothing shut, so there is nothing to wait for (D197).
  assert.equal(waitsForSetup(null, { onAServer: true, mustChangePassword: false }), false);
  // A temporary password is refused the read; the shell sends that person to My account.
  assert.equal(waitsForSetup(null, { onAServer: false, mustChangePassword: true }), false);
});
