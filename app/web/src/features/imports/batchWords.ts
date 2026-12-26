/**
 * What the Imports page says a batch came to: its figures and its words, kept out of the components
 * so that `batchWords.test.mjs` holds them on Node (D270).
 *
 * **Figures that stand side by side are parts of one total.** The page showed *41 admitted · 30
 * sellable now · 5 cloud password · 9 refused* over a batch of 50: two of the four are inside the
 * first, and 6 accounts were in none. Every account of a batch is in one part here.
 */

import type { DeliveryFolder, ImportPreview, ImportScan, ImportSummary } from "../../api/client";
import type { BatchRow } from "./manyFolders.ts";
import { needsALook } from "./scanWords.ts";

export type Part = {
  key: string;
  label: string;
  value: number;
  tone: "good" | "warn" | "bad" | "strong" | "neutral";
  /** Its colour in a bar: a flat token. */
  color: string;
};

const COLOR: Record<Part["tone"], string> = {
  good: "var(--c-good)",
  warn: "var(--c-warn)",
  bad: "var(--c-bad)",
  // The strongest neutral. It was the accent, the brand's red, and in the light theme *sold*
  // was the colour of *dead*.
  strong: "var(--c-ink)",
  neutral: "var(--c-line-strong)",
};

const part = (key: string, label: string, value: number, tone: Part["tone"]): Part => ({
  key,
  label,
  value,
  tone,
  color: COLOR[tone],
});

const some = (parts: Part[]): Part[] => parts.filter((one) => one.value > 0);

/**
 * Where the accounts of a batch are now, by Inventory's own tabs, best first. The last words are
 * *dead*; what the others leave over is *set aside*, so the parts are always the whole.
 */
export function whereTheyAre(scan: ImportScan | undefined): Part[] {
  if (!scan || scan.total === 0) return [];
  const at = (state: string) => scan.availability[state] ?? 0;
  const twofa = scan.twofa_waiting;
  const held = at("held") + at("offered");
  const aside =
    scan.total - at("sellable") - twofa - at("unverified") - held - at("sold") - scan.rejected;
  return some([
    part("sale", "for sale", at("sellable"), "good"),
    part("twofa", "in 2FA Waiting", twofa, "warn"),
    part("unproved", scan.done === false ? "still being checked" : "not proved yet", at("unverified"), "neutral"),
    part("held", "held", held, "neutral"),
    part("sold", "sold", at("sold"), "strong"),
    part("aside", "set aside", aside, "neutral"),
    part("dead", "dead", scan.rejected, "bad"),
  ]);
}

/** Where Inventory lists each part, so that a figure opens as many accounts as it says: *set aside*
 *  is set aside for no stated reason, frozen, deleted or a duplicate. `wall` is the health scan's. The
 *  server is asked these very questions by
 *  `tests/test_a_batchs_figure_opens_as_many_accounts_as_it_says.py`. */
export const WHERE: Record<string, string> = {
  sale: "availability=sellable",
  twofa: "twofa_waiting=true",
  wall: "twofa_wall=true",
  unproved: "availability=unverified",
  held: "availability=held&availability=offered",
  sold: "availability=sold",
  aside: "availability=quarantined&undispositioned=true&disposition=frozen&disposition=deleted&disposition=duplicate",
  dead: "disposition=dead&disposition=banned",
};

/** A batch in the history: what was kept, what was here before, and what was no good. */
export function batchResult(
  row: Pick<ImportSummary, "found_pairs" | "admitted" | "duplicates_skipped" | "refused" | "quarantined">,
): Part[] {
  const rest = row.found_pairs - row.admitted - row.duplicates_skipped - row.refused;
  // Waiting for a person since the import: said as *no longer here* until 2026-12-26.
  const aside = Math.min(row.quarantined, Math.max(0, rest));
  return some([
    part("kept", "kept", row.admitted, "good"),
    part("held", "already held", row.duplicates_skipped, "neutral"),
    part("dead", "dead", row.refused, "bad"),
    part("aside", "held aside", aside, "warn"),
    // In neither list any more: marked as seen, or deleted from Inventory.
    part("gone", "no longer here", rest - aside, "neutral"),
  ]);
}

/** The numbers in 2FA Waiting that no reset is coming for. */
const waiting = (scan: ImportScan) => Math.max(0, (scan.outcomes.needs_2fa ?? 0) - scan.twofa_reset);

/** What a finished batch says of signing in. *Every account signs in* was said of accounts
 *  that nobody had dialled: those in 2FA Waiting since the import, and those a buyer has. */
export function signInWords(scan: ImportScan | undefined): string {
  if (!scan) return "";
  const unproved = scan.availability.unverified ?? 0;
  if (unproved > 0) {
    return `${number(unproved)} ${unproved === 1 ? "has" : "have"} not been proved to sign in yet: Scan again asks.`;
  }
  const neverAsked = waiting(scan) + (scan.outcomes.sold_before ?? 0);
  if (neverAsked === 0) return "Every account signs in.";
  const proved = scan.admitted - neverAsked;
  return proved > 0 ? `${number(proved)} ${proved === 1 ? "signs" : "sign"} in.` : "";
}

/** …and of the cloud passwords in the way. A reset is promised only where one is coming. */
export function passwordWords(scan: ImportScan | undefined): string {
  if (!scan) return "";
  const reset = scan.twofa_reset;
  const others = waiting(scan);
  return [
    reset > 0 &&
      `${number(reset)} ${reset === 1 ? "has a cloud password: its" : "have a cloud password: the"} 7-day reset is queued.`,
    others > 0 &&
      `${number(others)} ${others === 1 ? "waits" : "wait"} in 2FA Waiting for a cloud password that is not here.`,
  ]
    .filter(Boolean)
    .join(" ");
}

export const STEPS = ["Folder", "Pre-scan", "Import", "Health scan"] as const;

/** The step a stage is on; past the last when everything is done. The review is the pre-scan's
 *  answer: as a step of its own it was a fifth box that nobody ever waited in. */
export function stepOf(stage: "source" | "prescan" | "review" | "importing" | "health" | "done"): number {
  return { source: 0, prescan: 1, review: 1, importing: 2, health: 3, done: STEPS.length }[stage];
}

const number = (n: number) => n.toLocaleString("en-US");

/** What a person has to know about one folder of several, besides how many are new. Each was a
 *  column of its own, and in most folders a column of zeros. */
export function folderNotes(preview: ImportPreview): Note[] {
  const look = needsALook(preview);
  const notes: Note[] = [];
  if (preview.found + look === 0) notes.push({ text: "no account files", tone: "warn" });
  if (preview.duplicates) notes.push({ text: `${number(preview.duplicates)} already held`, tone: "neutral" });
  if (look) notes.push({ text: `${number(look)} need a look`, tone: "warn" });
  if (preview.proxy_failing) {
    notes.push({ text: `${number(preview.proxy_failing)} with an exit not answering`, tone: "bad" });
  }
  return notes;
}

/** What a folder holds, before anything is copied: new, here already, and what needs a person. */
export function previewParts(preview: ImportPreview): Part[] {
  return some([
    part("new", "new", preview.new, "good"),
    part("held", "already held", preview.duplicates, "neutral"),
    part("look", "need a look", needsALook(preview), "warn"),
  ]);
}

/** The folders of several that an import takes: those that were read and hold something. An empty
 *  one would be a batch of nothing, with an ID of its own. */
export function foldersToImport(rows: readonly BatchRow[]): string[] {
  return rows
    .filter((row) => row.stage === "done" && row.preview !== null && row.preview.found + needsALook(row.preview) > 0)
    .map((row) => row.input);
}

/** The recent folders worth a button. One with no account file at its top level is a folder of
 *  folders (*December*, over *26 December*), and a pre-scan of it is no answer. */
export function worthOffering<T extends Pick<DeliveryFolder, "pairs" | "imported_as">>(folders: readonly T[]): T[] {
  return folders.filter((folder) => folder.pairs > 0 || folder.imported_as !== null);
}

export type Note = { text: string; tone: "neutral" | "warn" | "bad" };

/** What to know about a folder before it is imported, the worst first: a line each. */
export function previewNotes(preview: ImportPreview): Note[] {
  const notes: Note[] = [];
  const add = (count: number, tone: Note["tone"], one: string, many = one) => {
    if (count > 0) notes.push({ text: `${number(count)} ${count === 1 ? one : many}`, tone });
  };
  if (preview.proxy_failing > 0) {
    // Past forty-eight exits a sample is dialled, and the count is of the pairs behind those.
    const sampled = (preview.exits_tried ?? 0) < (preview.exits ?? 0);
    const of = sampled ? ` (${number(preview.exits_tried ?? 0)} of ${number(preview.exits ?? 0)} exits tried)` : "";
    const has = preview.proxy_failing === 1 ? "has" : "have";
    notes.push({ text: `${number(preview.proxy_failing)} ${has} an exit that is not answering${of}`, tone: "bad" });
  }
  add(preview.incomplete, "bad", "has no API credentials and is held aside", "have no API credentials and are held aside");
  add(preview.twofa_protected, "warn", "has a cloud password: it waits in 2FA Waiting for the 7-day reset", "have a cloud password: they wait in 2FA Waiting for the 7-day reset");
  add(preview.twofa_wall, "warn", "was saved at the password wall: it goes to 2FA Waiting and cannot be sold from here", "were saved at the password wall: they go to 2FA Waiting and cannot be sold from here");
  add(preview.twofa_timer, "warn", "has the registrator's reset running: it goes to 2FA Waiting until its date", "have the registrator's reset running: they go to 2FA Waiting until their date");
  add(preview.twofa_reregister, "neutral", "was reset by the registrator: this session is dead, and a new pair will replace it", "were reset by the registrator: these sessions are dead, and new pairs will replace them");
  add(preview.resolves_orphans, "neutral", "completes a pair that was waiting for its other half", "complete pairs that were waiting for their other half");
  for (const warning of preview.warnings) notes.push({ text: warning, tone: "warn" });
  return notes;
}
