/**
 * The words, formatting helpers, and view shapes of AI on center (D221).
 *
 * Pure: no React, no fetching, no runtime imports so Node's native test runner executes it directly.
 */

export const TOOL_LABELS: Record<string, string> = {
  overview: "Dashboard",
  stock: "Stock",
  sales_summary: "Sales",
  best_prices: "Prices",
  price_changes: "Price moves",
  recent_runs: "Runs",
  imports: "Imports",
  account: "Account",
  needs_attention: "Bell",
  sellers: "Sellers",
  activity_log: "Activity",
  fleet: "Hub",
};

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name.replace(/_/g, " ");
}

/** The lookups under an answer, each once, in the order first made, keeping cumulative timing. */
export function toolChips(
  runs: { name: string; ok: boolean; ms?: number }[],
): { name: string; label: string; ok: boolean; ms?: number }[] {
  const seen = new Map<string, { name: string; label: string; ok: boolean; ms?: number }>();
  for (const run of runs) {
    const kept = seen.get(run.name);
    if (kept) {
      kept.ok = kept.ok && run.ok;
      if (run.ms !== undefined) kept.ms = (kept.ms ?? 0) + run.ms;
    } else {
      const entry: { name: string; label: string; ok: boolean; ms?: number } = {
        name: run.name,
        label: toolLabel(run.name),
        ok: run.ok,
      };
      if (run.ms !== undefined) entry.ms = run.ms;
      seen.set(run.name, entry);
    }
  }
  return [...seen.values()];
}

/** Tokens in a few characters: 950, 1.2k, 48k, 3.1M. */
export function tokens(count: number): string {
  if (count < 1000) return String(count);
  if (count < 1_000_000) return `${(count / 1000).toFixed(count < 10_000 ? 1 : 0)}k`;
  return `${(count / 1_000_000).toFixed(1)}M`;
}

/** Compact elapsed timing label: 420ms, 1.8s. */
export function formatDurationMs(ms: number | null | undefined): string | null {
  if (ms === null || ms === undefined || ms < 0 || !Number.isFinite(ms)) return null;
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

/** A sentence for an answer that stopped short, or null when it did not. */
export function stoppedWords(stopped: string | null | undefined): string | null {
  if (!stopped) return null;
  if (stopped === "refusal") return "The model declined this one.";
  if (stopped === "max_tokens") return "The answer was cut at its length limit.";
  if (stopped === "rounds") return "It needed more lookups than one question may make.";
  return null;
}

/** Markdown-lite blocks for crisp readable answers: headings, fenced code, tables, lists, paragraphs. */
export type Block =
  | { kind: "p"; text: string }
  | { kind: "h"; level: 2 | 3; text: string }
  | { kind: "code"; lang: string; text: string }
  | { kind: "table"; headers: string[]; rows: string[][] }
  | { kind: "ul" | "ol"; items: string[] };

function isTableRow(line: string): boolean {
  return line.startsWith("|") && line.endsWith("|") && line.includes("|");
}

function isTableSeparator(line: string): boolean {
  if (!isTableRow(line)) return false;
  const cells = line
    .slice(1, -1)
    .split("|")
    .map((c) => c.trim());
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function splitTableCells(line: string): string[] {
  return line
    .slice(1, -1)
    .split("|")
    .map((c) => c.trim());
}

export function blocks(text: string): Block[] {
  const out: Block[] = [];
  const lines = text.replace(/\r/g, "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (line.startsWith("```")) {
      const lang = line.slice(3).trim();
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        body.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // consume closing ```
      out.push({ kind: "code", lang, text: body.join("\n") });
      continue;
    }

    if (
      isTableRow(line) &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1].trim())
    ) {
      const headers = splitTableCells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && isTableRow(lines[i].trim())) {
        rows.push(splitTableCells(lines[i].trim()));
        i += 1;
      }
      out.push({ kind: "table", headers, rows });
      continue;
    }

    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    if (heading) {
      const level = heading[1].length >= 3 ? 3 : 2;
      out.push({ kind: "h", level, text: heading[2].trim() });
      i += 1;
      continue;
    }

    const bullet = /^([-*•])\s+(.*)$/.exec(line);
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line);
    const last = out[out.length - 1];
    if (bullet || numbered) {
      const kind = bullet ? "ul" : "ol";
      const item = (bullet ? bullet[2] : numbered![1]).trim();
      if (last && last.kind === kind) last.items.push(item);
      else out.push({ kind, items: [item] });
      i += 1;
      continue;
    }

    if (line) {
      if (last && last.kind === "p" && raw.startsWith(" ")) last.text += ` ${line}`;
      else out.push({ kind: "p", text: line });
    }
    i += 1;
  }
  return out;
}

/** `**bold**` within a line, kept exported for compatibility. */
export function boldRuns(text: string): { text: string; bold: boolean }[] {
  const runs: { text: string; bold: boolean }[] = [];
  const pattern = /\*\*([^*]+)\*\*/g;
  let at = 0;
  for (let match = pattern.exec(text); match; match = pattern.exec(text)) {
    if (match.index > at) runs.push({ text: text.slice(at, match.index), bold: false });
    runs.push({ text: match[1], bold: true });
    at = match.index + match[0].length;
  }
  if (at < text.length) runs.push({ text: text.slice(at), bold: false });
  return runs;
}

export type InlineRun = { kind: "text" | "bold" | "code"; text: string };

/** Parse `**bold**` and `` `code` `` spans within a line without allocating nested regex passes. */
export function inlineRuns(text: string): InlineRun[] {
  const runs: InlineRun[] = [];
  const pattern = /(\*\*([^*]+)\*\*|`([^`]+)`)/g;
  let at = 0;
  for (let match = pattern.exec(text); match; match = pattern.exec(text)) {
    if (match.index > at) runs.push({ kind: "text", text: text.slice(at, match.index) });
    if (match[2] !== undefined) runs.push({ kind: "bold", text: match[2] });
    else if (match[3] !== undefined) runs.push({ kind: "code", text: match[3] });
    at = match.index + match[0].length;
  }
  if (at < text.length) runs.push({ kind: "text", text: text.slice(at) });
  return runs;
}

export const STARTERS = [
  "How did sales go this week, by buyer?",
  "What needs my attention right now?",
  "Which country pays best today?",
  "Why did the last run stop?",
];

export type StarterGroup = {
  title: string;
  items: { label: string; question: string }[];
};

export const STARTER_GROUPS: StarterGroup[] = [
  {
    title: "Sales & Revenue",
    items: [
      { label: "Weekly sales breakdown", question: "How did sales go this week, by buyer?" },
      { label: "Today's cashflow", question: "Summarize today's sales, confirmed revenue, and any refused accounts." },
    ],
  },
  {
    title: "Stock & Prices",
    items: [
      { label: "Top paying countries", question: "Which countries pay the best price today and how much sellable stock do we have for them?" },
      { label: "24h price movements", question: "Which buyer prices moved up or down in the last 24 hours?" },
    ],
  },
  {
    title: "Runs & Accounts",
    items: [
      { label: "Last run status", question: "Why did the last selling run stop and what did it book?" },
      { label: "Stuck or blocked stock", question: "Which accounts are currently blocked from selling and what is holding them?" },
    ],
  },
  {
    title: "Attention & Fleet",
    items: [
      { label: "Action checklist", question: "What needs my attention right now, ranked by priority?" },
      { label: "Connected sellers health", question: "Are all connected Telegram selling accounts and exits healthy right now?" },
    ],
  },
];

export const FOLLOW_UPS = [
  "Break that down by country",
  "Which action should I take next?",
  "Compare with the last 7 days",
];

export type ThreadDateBucket<T extends { updated_at: string }> = {
  label: "Today" | "Yesterday" | "This week" | "Earlier";
  items: T[];
};

export function groupThreadsByDate<T extends { updated_at: string }>(
  threads: T[],
  now = new Date(),
): ThreadDateBucket<T>[] {
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;
  const startWeek = startToday - 6 * 86_400_000;

  const buckets: Record<ThreadDateBucket<T>["label"], T[]> = {
    Today: [],
    Yesterday: [],
    "This week": [],
    Earlier: [],
  };

  for (const item of threads) {
    const ts = Date.parse(item.updated_at);
    if (!Number.isFinite(ts) || ts >= startToday) buckets.Today.push(item);
    else if (ts >= startYesterday) buckets.Yesterday.push(item);
    else if (ts >= startWeek) buckets["This week"].push(item);
    else buckets.Earlier.push(item);
  }

  return (["Today", "Yesterday", "This week", "Earlier"] as const)
    .filter((label) => buckets[label].length > 0)
    .map((label) => ({ label, items: buckets[label] }));
}
