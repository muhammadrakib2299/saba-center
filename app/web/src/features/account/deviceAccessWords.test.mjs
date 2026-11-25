/* What Device access says under its boxes (D237; the second review, rev:window-frame-4). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { deviceAccessWords } from "./deviceAccessWords.ts";

const ADMIN = ["Administrator Privilege", "Firewall Management", "Software Installation"];
const OTHERS = ["File Read", "File Write", "Network Access", "Browser Automation"];

/** A check's result for each capability: granted, and working or not. */
function verification({ failing = [], isAdmin = false, needsElevation = [] } = {}) {
  const results = {};
  for (const name of [...ADMIN, ...OTHERS]) {
    const ok = !failing.includes(name);
    results[name] = {
      state: ok ? "verified" : needsElevation.includes(name) ? "needs_elevation" : "unavailable",
      granted: true,
      ok,
      detail: "",
      needs_elevation: needsElevation.includes(name),
      checked_at: "2026-11-25T10:00:00Z",
    };
  }
  const granted = ADMIN.length + OTHERS.length;
  return {
    checked_at: "2026-11-25T10:00:00Z",
    granted_count: granted,
    verified_ok: granted - failing.length,
    unavailable: failing.filter((name) => !needsElevation.includes(name)),
    needs_elevation: needsElevation,
    all_verified: failing.length === 0,
    is_admin: isAdmin,
    results,
  };
}

/** What `GET /system/permissions` answers on a fresh PC: everything allowed, nothing saved. */
function permissions({ isAdmin = false, allAccess = true, grantedCount = 7, needsElevation = [] } = {}) {
  return {
    completed: false,
    all_access: allAccess,
    granted_permissions: [],
    total_count: 7,
    granted_count: grantedCount,
    sensitive_count: 0,
    completed_at: null,
    device_info: { is_admin: isAdmin },
    admin_capabilities: ADMIN,
    needs_elevation: needsElevation,
    can_elevate: false,
    last_verification: null,
  };
}

const START_BAT = { checking: false, elevateHere: true };
const INSTALLED_APP = { checking: false, elevateHere: false };

test("in the installed app the Administrator capabilities are not counted as not working", () => {
  // A standard user: the three fail, and the check calls them unavailable, since no restart is
  // offered there. Nothing in the installed app uses them, and nothing there could give them.
  const checked = verification({ failing: ADMIN });
  assert.equal(deviceAccessWords(permissions(), checked, INSTALLED_APP).access, "On");
  // What else fails is still said.
  const offline = verification({ failing: [...ADMIN, "Network Access"] });
  assert.equal(deviceAccessWords(permissions(), offline, INSTALLED_APP).access, "On · 1 not working");
});

test("started by start.bat they count, and the second box says how many need the restart", () => {
  const checked = verification({ failing: ADMIN, needsElevation: ADMIN });
  const words = deviceAccessWords(permissions({ needsElevation: ADMIN }), checked, START_BAT);
  assert.deepEqual(words, { access: "On · 3 not working", admin: "No · 3 need it" });
});

test("as Administrator nothing is left out, and the second box says so", () => {
  const checked = verification({ isAdmin: true, failing: ["Browser Automation"] });
  for (const where of [START_BAT, INSTALLED_APP]) {
    const words = deviceAccessWords(permissions({ isAdmin: true }), checked, where);
    assert.deepEqual(words, { access: "On · 1 not working", admin: "Yes" });
  }
});

test("a result from another elevation is not read until the next check", () => {
  // Taken as a standard user; the app runs as Administrator now.
  const stale = verification({ failing: ADMIN, needsElevation: ADMIN });
  const words = deviceAccessWords(permissions({ isAdmin: true }), stale, START_BAT);
  assert.deepEqual(words, { access: "On", admin: "Yes" });
  // With no result yet, the second box reads the live answer.
  const live = deviceAccessWords(permissions({ needsElevation: ADMIN }), null, START_BAT);
  assert.deepEqual(live, { access: "On", admin: "No · 3 need it" });
});

test("checking, partly on and off", () => {
  const checked = verification({ failing: ADMIN });
  assert.equal(deviceAccessWords(permissions(), checked, { ...INSTALLED_APP, checking: true }).access, "Checking…");
  assert.equal(deviceAccessWords(permissions({ allAccess: false }), null, INSTALLED_APP).access, "Partly on");
  assert.equal(
    deviceAccessWords(permissions({ allAccess: false, grantedCount: 0 }), null, INSTALLED_APP).access,
    "Off",
  );
  assert.equal(deviceAccessWords(permissions(), null, START_BAT).admin, "No · not needed");
});
