/**
 * The first-run setup, as data: the three steps, how the workstation's facts read as a
 * checklist, and how the grant is made of groups. Pure, so the node tests can hold it; the screen
 * only draws what comes out of here.
 */

import type { Workstation, WorkstationTool } from "../../api/client";
import type { CapabilityGroup } from "./permissionsData";

export type Tone = "good" | "warn" | "bad" | "neutral" | "accent";

/** Workstation → Device access → Ready. A Verification step stood between the last two until
 *  the operator asked for it to go (2026-11-09); capabilities are verified from My account →
 *  Device access, where *Verify now* lives. */
export const SETUP_STEPS = [
  { key: "workstation", label: "Workstation", hint: "What this PC already has" },
  { key: "access", label: "Device access", hint: "What the app may use here" },
  { key: "ready", label: "Ready", hint: "Open TG Sell" },
] as const;

export type SetupStepKey = (typeof SETUP_STEPS)[number]["key"];

export function stepIndex(key: SetupStepKey): number {
  return SETUP_STEPS.findIndex((step) => step.key === key);
}

export function nextStep(key: SetupStepKey): SetupStepKey | null {
  const next = SETUP_STEPS[stepIndex(key) + 1];
  return next ? next.key : null;
}

export function prevStep(key: SetupStepKey): SetupStepKey | null {
  const prev = SETUP_STEPS[stepIndex(key) - 1];
  return prev ? prev.key : null;
}

/* ------------------------------------------------------------------ readiness */

export type ReadinessState = "ready" | "pending" | "missing" | "failed" | "optional";

export type ReadinessRow = {
  key: string;
  label: string;
  /** One line: where it is, or what is still to come. */
  detail: string;
  state: ReadinessState;
  tone: Tone;
  /** The stamp's word. */
  pill: string;
  /** Megabytes still to fetch, when the row is a download to come. */
  pendingMb?: number;
};

const TOOL_LABEL: Record<WorkstationTool["state"], { pill: string; state: ReadinessState; tone: Tone }> = {
  present: { pill: "Ready", state: "ready", tone: "good" },
  missing: { pill: "To fetch", state: "missing", tone: "warn" },
};

function toolRow(tool: WorkstationTool): ReadinessRow {
  // A server older than this screen may still say a state it no longer has: read it as "to fetch".
  const kind = TOOL_LABEL[tool.state] ?? TOOL_LABEL.missing;
  const detail =
    tool.state === "present"
      ? tool.where === "tools"
        ? "in the project's tools folder"
        : "found on this PC"
      : `${tool.approx_mb} MB · fetched and checked on the next start`;
  return {
    key: `tool:${tool.key}`,
    label: tool.label,
    detail,
    state: kind.state,
    tone: kind.tone,
    pill: kind.pill,
    pendingMb: tool.state === "missing" ? tool.approx_mb : undefined,
  };
}

/** The workstation's facts as the checklist the screen draws, the interface first. */
export function readinessRows(workstation: Workstation): ReadinessRow[] {
  const rows: ReadinessRow[] = [];
  const ui = workstation.interface;
  rows.push(
    ui.state === "missing"
      ? { key: "interface", label: "The interface", detail: "not built yet — start.bat builds it on the next start", state: "missing", tone: "warn", pill: "Not built" }
      : ui.state === "stale"
        ? { key: "interface", label: "The interface", detail: "built; the source has moved since, and the next start rebuilds it", state: "ready", tone: "good", pill: "Built" }
        : { key: "interface", label: "The interface", detail: "built from the current source", state: "ready", tone: "good", pill: "Built" },
  );
  const browser = workstation.browser;
  rows.push(
    browser.path
      ? { key: "browser", label: "The app window", detail: `${browser.name ?? "Chromium"} · ${browser.kind === "portable" ? "the project's own copy" : "installed on this PC"}`, state: "ready", tone: "good", pill: "Found" }
      : { key: "browser", label: "The app window", detail: "no Chromium here; the app opens in a browser tab instead", state: "optional", tone: "neutral", pill: "Tab" },
  );
  const node = workstation.node;
  rows.push(
    node.present
      ? { key: "node", label: "Node.js", detail: `${node.version} · ${node.source === "portable" ? "the portable copy in .tools" : "on this PC"}`, state: "ready", tone: "good", pill: "Ready" }
      : { key: "node", label: "Node.js", detail: "not needed until the interface is rebuilt; start.bat fetches it then", state: "optional", tone: "neutral", pill: "Not needed" },
  );
  for (const tool of workstation.tools) rows.push(toolRow(tool));
  return rows;
}

/** Ready out of the rows that count; optional rows are neither. */
export function readinessSummary(rows: ReadinessRow[]): { ready: number; total: number; pending: number; toFetchMb: number } {
  const counted = rows.filter((row) => row.state !== "optional");
  return {
    ready: counted.filter((row) => row.state === "ready").length,
    total: counted.length,
    pending: counted.filter((row) => row.state === "pending").length,
    toFetchMb: rows.reduce((sum, row) => sum + (row.pendingMb ?? 0), 0),
  };
}

/* ----------------------------------------------------------------- the grant */

export type GroupState = "on" | "off" | "partial";

/** Whether every, no or some capability of the group is in the grant. */
export function groupState(granted: ReadonlySet<string>, group: CapabilityGroup): GroupState {
  const on = group.items.filter((capability) => granted.has(capability.name)).length;
  if (on === 0) return "off";
  return on === group.items.length ? "on" : "partial";
}

/** The grant with one whole group turned on or off. */
export function withGroup(granted: ReadonlySet<string>, group: CapabilityGroup, on: boolean): Set<string> {
  const next = new Set(granted);
  for (const capability of group.items) {
    if (on) next.add(capability.name);
    else next.delete(capability.name);
  }
  return next;
}

/** Every capability, or none. */
export function withAll(groups: readonly CapabilityGroup[], on: boolean): Set<string> {
  return new Set(on ? groups.flatMap((group) => group.items.map((capability) => capability.name)) : []);
}

/** What stops working when a group is off — one line, the operator's own words for the features. */
export const GROUP_CONSEQUENCE: Record<string, string> = {
  "System & OS": "TG Lab, the bundled tools and the app window's controls",
  "Files & Data": "the database and the vault — the app cannot run without them",
  "Network & Browser": "Telegram, the proxies, the buyers and TG Lab",
  "Devices & Approval": "device checks and the confirmation on destructive actions",
};

export function accessSummary(granted: ReadonlySet<string>, groups: readonly CapabilityGroup[]): { text: string; groupsOn: number; all: boolean; none: boolean } {
  const total = groups.reduce((sum, group) => sum + group.items.length, 0);
  const groupsOn = groups.filter((group) => groupState(granted, group) === "on").length;
  const all = granted.size === total && total > 0;
  const none = granted.size === 0;
  const text = all
    ? `All ${total} capabilities allowed · ${groups.length} of ${groups.length} groups`
    : none
      ? `Nothing allowed · ${total} capabilities off`
      : `${granted.size} of ${total} capabilities · ${groupsOn} of ${groups.length} groups on`;
  return { text, groupsOn, all, none };
}
