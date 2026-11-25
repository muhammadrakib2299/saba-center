import assert from "node:assert/strict";
import { test } from "node:test";

import { lockedWhileSettingUp, routeWhileSettingUp, setupState } from "./setupGate.ts";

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

test("until then every page sends you to setup — except setup itself and your own account", () => {
  const notYet = setupState(onboarding(true, false));
  for (const path of ["/dashboard", "/imports", "/inventory", "/prices", "/profile", "/settings", "/activity", "/tglab"]) {
    assert.equal(routeWhileSettingUp(path, notYet), "/setup", path);
  }
  assert.equal(routeWhileSettingUp("/setup", notYet), null);
  assert.equal(routeWhileSettingUp("/account", notYet), null);
  assert.equal(routeWhileSettingUp("/account/sessions", notYet), null);
  // A path that only starts the same way is not the same page.
  assert.equal(routeWhileSettingUp("/accounts-export", notYet), "/setup");
});

test("once it is done, nothing is redirected", () => {
  const done = setupState(onboarding(true, true));
  for (const path of ["/dashboard", "/imports", "/setup", "/account"]) {
    assert.equal(routeWhileSettingUp(path, done), null, path);
  }
});

test("while the answer is not in yet, nothing is redirected — the shell waits instead", () => {
  assert.equal(setupState(undefined), null);
  assert.equal(routeWhileSettingUp("/imports", null), null);
});

test("on a server neither connection holds anything shut — they are optional there (D197)", () => {
  // The owner, 2026-11-20: Telegram is not to be mandatory on center.sabamobela.com.
  const none = setupState(onboarding(false, false), true);
  assert.deepEqual(none, { telegram: false, proxy: false, done: true });
  for (const path of ["/dashboard", "/imports", "/inventory", "/profile", "/settings"]) {
    assert.equal(routeWhileSettingUp(path, none), null, path);
    assert.equal(lockedWhileSettingUp(path, none), false, path);
  }
  // What is connected is still reported as it is, for the checklist.
  assert.deepEqual(setupState(onboarding(true, false), true), { telegram: true, proxy: false, done: true });
  // On a PC nothing changes: the guided setup still comes first.
  assert.equal(setupState(onboarding(false, true), false).done, false);
  assert.equal(setupState(onboarding(false, true)).done, false);
});

test("a rail item is locked by where it leads, its query string aside", () => {
  const notYet = setupState(onboarding(false, false));
  assert.equal(lockedWhileSettingUp("/imports", notYet), true);
  assert.equal(lockedWhileSettingUp("/profile?tab=proxy", notYet), true);
  assert.equal(lockedWhileSettingUp("/account?tab=security", notYet), false);
  assert.equal(lockedWhileSettingUp("/imports", setupState(onboarding(true, true))), false);
});
