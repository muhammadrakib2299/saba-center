/**
 * What `start.bat` has put on this PC, as the checklist *This PC* draws (`WorkstationPanel`).
 * Pure, so the node tests can hold it; the panel only draws what comes out of here.
 *
 * It was the model of a three-step first-run wizard until 2026-11-12 — this workstation, device
 * access, ready — and the steps and the grant-by-groups helpers went with the wizard (**D111**).
 */

import type { Workstation, WorkstationTool } from "../../api/client";

export type Tone = "good" | "warn" | "bad" | "neutral" | "accent";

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
