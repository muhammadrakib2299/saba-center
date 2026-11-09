/**
 * The first-run setup, as data: the four steps, how the workstation's facts read as a checklist,
 * how the grant is made of groups, how a verification run is counted, and how its results are
 * paced onto the screen. Pure, so the node tests can hold it; the screen only draws what comes
 * out of here.
 */

import type {
  CapabilityVerification,
  DeviceVerification,
  Workstation,
  WorkstationTool,
} from "../../api/client";
import type { CapabilityGroup } from "./permissionsData";

export type Tone = "good" | "warn" | "bad" | "neutral" | "accent";

export const SETUP_STEPS = [
  { key: "workstation", label: "Workstation", hint: "What this PC already has" },
  { key: "access", label: "Device access", hint: "What the app may use here" },
  { key: "verify", label: "Verification", hint: "Each capability, tried once" },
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

/* ------------------------------------------------------------------ the device */

/** `platform.platform()` reads `Windows-11-10.0.26100-SP0`; a person reads `Windows 11 · build 26100`. */
export function systemLabel(osVersion: string, os: string): string {
  const match = /^Windows-(\d+)-(\d+\.\d+\.(\d+))/.exec(osVersion);
  if (match) return `Windows ${match[1]} · build ${match[3]}`;
  return osVersion || os;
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
      ? { key: "interface", label: "The interface", detail: "not built yet — run.cmd builds it on the next start", state: "missing", tone: "warn", pill: "Not built" }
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

/* --------------------------------------------------------------- verification */

export const STATE_LABEL: Record<CapabilityVerification["state"], { label: string; tone: Tone }> = {
  verified: { label: "Verified", tone: "good" },
  needs_elevation: { label: "Needs admin", tone: "warn" },
  unavailable: { label: "Not available", tone: "warn" },
  not_granted: { label: "Not granted", tone: "neutral" },
};

export type VerificationCounts = {
  granted: number;
  verified: number;
  needsAdmin: number;
  unavailable: number;
  notGranted: number;
};

export function verificationCounts(verification: DeviceVerification | null, total: number): VerificationCounts {
  if (!verification) return { granted: 0, verified: 0, needsAdmin: 0, unavailable: 0, notGranted: total };
  const states = Object.values(verification.results ?? {}).map((result) => result.state);
  return {
    granted: verification.granted_count,
    verified: verification.verified_ok,
    needsAdmin: states.filter((state) => state === "needs_elevation").length,
    unavailable: states.filter((state) => state === "unavailable").length,
    notGranted: states.filter((state) => state === "not_granted").length,
  };
}

/** The one sentence under the bar when the run is done. */
export function verificationSummary(counts: VerificationCounts): { text: string; tone: Tone } {
  if (counts.granted === 0) return { text: "Nothing was granted, so nothing was checked", tone: "neutral" };
  const parts = [`${counts.verified} of ${counts.granted} verified`];
  if (counts.needsAdmin) parts.push(`${counts.needsAdmin} need${counts.needsAdmin === 1 ? "s" : ""} Administrator`);
  if (counts.unavailable) parts.push(`${counts.unavailable} not available on this PC yet`);
  const tone: Tone = counts.verified === counts.granted ? "good" : "warn";
  return { text: parts.join(" · "), tone };
}

/**
 * The bar while the server is still checking: it rises quickly and slows towards 90, never
 * reaching it, so a slow machine reads as *still going* rather than *stuck at the end*. The
 * remaining ten percent belong to the results arriving.
 */
export function progressWhileChecking(elapsedMs: number, expectedMs = 6000): number {
  if (elapsedMs <= 0) return 0;
  return Math.min(90, Math.round(90 * (1 - Math.exp(-elapsedMs / (expectedMs / 3)))));
}

/** How many of `total` rows have been revealed `elapsedMs` after the results arrived. */
export function revealedCount(total: number, elapsedMs: number, durationMs = 1400): number {
  if (total <= 0) return 0;
  if (elapsedMs >= durationMs) return total;
  return Math.min(total, Math.max(0, Math.ceil((total * elapsedMs) / durationMs)));
}

/** The bar once results are in: the last ten percent follow the rows onto the screen. */
export function progressWhileRevealing(revealed: number, total: number): number {
  if (total <= 0) return 100;
  return Math.min(100, 90 + Math.round((10 * revealed) / total));
}
