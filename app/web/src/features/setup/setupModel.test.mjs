import assert from "node:assert/strict";
import { test } from "node:test";

import {
  GROUP_CONSEQUENCE,
  SETUP_STEPS,
  accessSummary,
  groupState,
  nextStep,
  prevStep,
  progressWhileChecking,
  progressWhileRevealing,
  readinessRows,
  readinessSummary,
  revealedCount,
  stepIndex,
  systemLabel,
  verificationCounts,
  verificationSummary,
  withAll,
  withGroup,
} from "./setupModel.ts";
import { CAPABILITY_GROUPS } from "./permissionsData.ts";

const tool = (key, state) => ({
  key,
  label: key,
  approx_mb: 77,
  present: state === "present",
  where: state === "present" ? "tools" : null,
  state,
});

const workstation = (over = {}) => ({
  checked_at: "2026-11-09T00:00:00Z",
  app: { version: "0.1.0", data_dir: "D:\\x\\data", python: "3.14.10", executable: "python" },
  device: { os: "Windows", is_admin: false, status: "Standard User" },
  interface: { state: "fresh", built_at: "2026-11-09T00:00:00Z" },
  node: { present: true, version: "v22.20.0", source: "portable", path: ".tools\\node\\node.exe" },
  browser: { path: "C:\\chrome.exe", name: "chrome.exe", kind: "installed" },
  tools: [tool("adb", "present"), tool("telegram_portable", "missing"), tool("chromium", "present")],
  ...over,
});

test("the four steps walk forward and back, and stop at the ends", () => {
  assert.equal(SETUP_STEPS.length, 4);
  assert.equal(stepIndex("workstation"), 0);
  assert.equal(nextStep("workstation"), "access");
  assert.equal(nextStep("ready"), null);
  assert.equal(prevStep("access"), "workstation");
  assert.equal(prevStep("workstation"), null);
});

test("the platform string reads as a person would say it", () => {
  assert.equal(systemLabel("Windows-11-10.0.26100-SP0", "Windows"), "Windows 11 · build 26100");
  assert.equal(systemLabel("Windows-10-10.0.19045-SP0", "Windows"), "Windows 10 · build 19045");
  assert.equal(systemLabel("Linux-6.8.0-generic-x86_64", "Linux"), "Linux-6.8.0-generic-x86_64");
  assert.equal(systemLabel("", "Darwin"), "Darwin");
});

test("the workstation reads as a checklist: interface, window, node, then the tools", () => {
  const rows = readinessRows(workstation());
  assert.deepEqual(
    rows.map((row) => [row.key, row.state, row.pill]),
    [
      ["interface", "ready", "Built"],
      ["browser", "ready", "Found"],
      ["node", "ready", "Ready"],
      ["tool:adb", "ready", "Ready"],
      ["tool:telegram_portable", "missing", "To fetch"],
      ["tool:chromium", "ready", "Ready"],
    ],
  );
  assert.match(rows[4].detail, /77 MB/);
  assert.match(rows[1].detail, /installed on this PC/);
});

test("a missing build, no browser and no node each say what happens instead", () => {
  const rows = readinessRows(
    workstation({
      interface: { state: "missing", built_at: null },
      browser: { path: null, name: null, kind: null },
      node: { present: false, version: null, source: null, path: null },
      tools: [],
    }),
  );
  assert.equal(rows[0].state, "missing");
  assert.equal(rows[1].state, "optional");
  assert.match(rows[1].detail, /browser tab/);
  assert.equal(rows[2].state, "optional");
});

test("a stale build still counts as built", () => {
  const [ui] = readinessRows(workstation({ interface: { state: "stale", built_at: "x" } }));
  assert.equal(ui.state, "ready");
  assert.match(ui.detail, /rebuilds/);
});

test("the summary counts what matters and leaves the optional rows out", () => {
  const summary = readinessSummary(readinessRows(workstation()));
  // interface, browser, node, adb, chromium ready; telegram_portable to fetch.
  assert.deepEqual(summary, { ready: 5, total: 6, pending: 0, toFetchMb: 77 });
});

test("the grant is made of whole groups", () => {
  const [system, files] = CAPABILITY_GROUPS;
  const all = withAll(CAPABILITY_GROUPS, true);
  assert.equal(all.size, CAPABILITY_GROUPS.reduce((sum, group) => sum + group.items.length, 0));
  assert.equal(groupState(all, system), "on");
  const withoutFiles = withGroup(all, files, false);
  assert.equal(groupState(withoutFiles, files), "off");
  assert.equal(groupState(withoutFiles, system), "on");
  assert.equal(withoutFiles.size, all.size - files.items.length);
  const back = withGroup(withoutFiles, files, true);
  assert.deepEqual([...back].sort(), [...all].sort());
  assert.equal(withAll(CAPABILITY_GROUPS, false).size, 0);
  // A grant saved by hand with half a group is read as partial, never rounded either way.
  const half = new Set(system.items.slice(0, 3).map((capability) => capability.name));
  assert.equal(groupState(half, system), "partial");
});

test("every group says what stops without it", () => {
  for (const group of CAPABILITY_GROUPS) assert.ok(GROUP_CONSEQUENCE[group.name], group.name);
});

test("the access line counts capabilities and groups", () => {
  const all = withAll(CAPABILITY_GROUPS, true);
  const total = all.size;
  assert.deepEqual(accessSummary(all, CAPABILITY_GROUPS), {
    text: `All ${total} capabilities allowed · 4 of 4 groups`,
    groupsOn: 4,
    all: true,
    none: false,
  });
  assert.deepEqual(accessSummary(new Set(), CAPABILITY_GROUPS), {
    text: `Nothing allowed · ${total} capabilities off`,
    groupsOn: 0,
    all: false,
    none: true,
  });
  const some = withGroup(all, CAPABILITY_GROUPS[3], false);
  const summary = accessSummary(some, CAPABILITY_GROUPS);
  assert.equal(summary.groupsOn, 3);
  assert.equal(summary.text, `${total - 2} of ${total} capabilities · 3 of 4 groups on`);
});

test("a verification is counted by state", () => {
  const verification = {
    checked_at: "x",
    granted_count: 4,
    verified_ok: 2,
    unavailable: ["Remote Access"],
    needs_elevation: ["Firewall Management"],
    all_verified: false,
    is_admin: false,
    results: {
      "File Read": { state: "verified" },
      "Database Access": { state: "verified" },
      "Firewall Management": { state: "needs_elevation" },
      "Remote Access": { state: "unavailable" },
      "Log Access": { state: "not_granted" },
    },
  };
  const counts = verificationCounts(verification, 5);
  assert.deepEqual(counts, { granted: 4, verified: 2, needsAdmin: 1, unavailable: 1, notGranted: 1 });
  const summary = verificationSummary(counts);
  assert.equal(summary.tone, "warn");
  assert.equal(summary.text, "2 of 4 verified · 1 needs Administrator · 1 not available on this PC yet");
  assert.equal(verificationCounts(null, 25).notGranted, 25);
  assert.equal(verificationSummary(verificationCounts(null, 25)).tone, "neutral");
});

test("all verified reads good, in one line", () => {
  const summary = verificationSummary({ granted: 3, verified: 3, needsAdmin: 0, unavailable: 0, notGranted: 0 });
  assert.deepEqual(summary, { text: "3 of 3 verified", tone: "good" });
});

test("the bar rises while checking and never claims the end", () => {
  assert.equal(progressWhileChecking(0), 0);
  const a = progressWhileChecking(1000);
  const b = progressWhileChecking(4000);
  const c = progressWhileChecking(60_000);
  assert.ok(a > 0 && a < b && b < c, "monotone");
  assert.ok(c <= 90, "capped under the results' share");
});

test("results reveal over the duration and the bar follows them to 100", () => {
  assert.equal(revealedCount(25, 0), 0);
  assert.equal(revealedCount(25, 700), 13);
  assert.equal(revealedCount(25, 1400), 25);
  assert.equal(revealedCount(25, 9999), 25);
  assert.equal(revealedCount(0, 500), 0);
  assert.equal(progressWhileRevealing(0, 25), 90);
  assert.equal(progressWhileRevealing(25, 25), 100);
  assert.equal(progressWhileRevealing(0, 0), 100);
});
