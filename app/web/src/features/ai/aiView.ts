/**
 * The words of AI on center (D221), kept apart from the screens so the node tests hold them.
 *
 * Pure: no React, no fetching.
 */

/** What each lookup the assistant can make is called on screen, under an answer. */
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

/** The lookups under an answer, each once, in the order first made. */
export function toolChips(runs: { name: string; ok: boolean }[]): { name: string; label: string; ok: boolean }[] {
  const seen = new Map<string, { name: string; label: string; ok: boolean }>();
  for (const run of runs) {
    const kept = seen.get(run.name);
    if (kept) kept.ok = kept.ok && run.ok;
    else seen.set(run.name, { name: run.name, label: toolLabel(run.name), ok: run.ok });
  }
  return [...seen.values()];
}

/** Tokens in a few characters: 950, 12.4k, 3.1M. */
export function tokens(count: number): string {
  if (count < 1000) return String(count);
  if (count < 1_000_000) return `${(count / 1000).toFixed(count < 10_000 ? 1 : 0)}k`;
  return `${(count / 1_000_000).toFixed(1)}M`;
}

/** A sentence for an answer that stopped short, or null when it did not. */
export function stoppedWords(stopped: string | null | undefined): string | null {
  if (!stopped) return null;
  if (stopped === "refusal") return "The model declined this one.";
  if (stopped === "max_tokens") return "The answer was cut at its length limit.";
  if (stopped === "rounds") return "It needed more lookups than one question may make.";
  return null;
}

/** An answer's text as blocks a screen can draw: paragraphs, and bullet lists kept together.
 *  Only what a model writes in a short answer: `- `/`* `/`• ` bullets and `1.` numbers. */
export type Block = { kind: "p"; text: string } | { kind: "ul" | "ol"; items: string[] };

export function blocks(text: string): Block[] {
  const out: Block[] = [];
  for (const raw of text.replace(/\r/g, "").split("\n")) {
    const line = raw.trim();
    const bullet = /^([-*•])\s+(.*)$/.exec(line);
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line);
    const last = out[out.length - 1];
    if (bullet || numbered) {
      const kind = bullet ? "ul" : "ol";
      const item = (bullet ? bullet[2] : numbered![1]).trim();
      if (last && last.kind === kind) last.items.push(item);
      else out.push({ kind, items: [item] });
    } else if (line) {
      if (last && last.kind === "p" && raw.startsWith(" ")) last.text += ` ${line}`;
      else out.push({ kind: "p", text: line });
    }
  }
  return out;
}

/** `**bold**` within a line, as runs: the one emphasis a short answer uses. */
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

/** Questions to start from, on an empty conversation. */
export const STARTERS = [
  "How did sales go this week, by buyer?",
  "What needs my attention right now?",
  "Which country pays best today?",
  "Why did the last run stop?",
];
