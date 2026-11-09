import assert from "node:assert/strict";
import { test } from "node:test";

import {
  GROUP_CONSEQUENCE,
  SETUP_STEPS,
  accessSummary,
  groupState,
  nextStep,
  prevStep,
  readinessRows,
  readinessSummary,
  stepIndex,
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

test("three steps — no verification — walk forward and back, and stop at the ends", () => {
  assert.deepEqual(
    SETUP_STEPS.map((step) => step.key),
    ["workstation", "access", "ready"],
  );
  assert.equal(stepIndex("ready"), 2);
  assert.equal(nextStep("workstation"), "access");
  assert.equal(nextStep("access"), "ready");
  assert.equal(nextStep("ready"), null);
  assert.equal(prevStep("ready"), "access");
  assert.equal(prevStep("workstation"), null);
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

test("a tool state an older server still sends reads as to fetch", () => {
  const rows = readinessRows(workstation({ tools: [tool("emulator", "off")] }));
  assert.equal(rows[3].state, "missing");
  assert.equal(rows[3].pill, "To fetch");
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
