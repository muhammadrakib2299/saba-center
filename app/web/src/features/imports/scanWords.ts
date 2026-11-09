/**
 * The health scan's words and numbers — the one line over the panel, and what a stop said —
 * kept out of the components so they can be held to their exact words on Node, without a DOM.
 */

import type { ImportScan, ImportStop } from "../../api/client";

function count(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** What the scan is doing right now, in one line. */
export function scanCaption(scan: ImportScan | undefined): string {
  if (!scan) return "starting";
  if (scan.verification_skipped) return "Verification skipped";
  // Withdrawn by *Stop importing* before they ran: neither checked nor waiting, said apart.
  const stopped = scan.stopped > 0 ? ` · ${scan.stopped} not dialled — stopped` : "";
  if (scan.done) return `${scan.checked} of ${scan.total} checked${stopped}`;
  if (scan.retrying > 0) {
    return `${scan.checked} of ${scan.total} checked · ${scan.retrying} getting a fresh exit${stopped}`;
  }
  // After a stop the only dials left are the ones already in flight: they finish, not wait.
  return `${scan.checked} of ${scan.total} checked · ${scan.pending} ${stopped ? "finishing" : "waiting"}${stopped}`;
}

/** The toast after *Stop importing*: what stopped, what is still finishing, and what to press
 *  for the rest — one sentence each, none of them a promise about work that is still running. */
export function stopSaid(result: ImportStop): string {
  const said: string[] = [];
  if (result.copy_stopped) {
    said.push(
      "The copy stops after the pair it is on — what was copied stays, unverified; the folder is untouched.",
    );
  }
  if (result.stopped > 0) said.push(`${count(result.stopped, "dial")} withdrawn before running.`);
  if (result.finishing > 0) {
    said.push(
      result.finishing === 1
        ? "1 already dialling finishes and records its verdict."
        : `${result.finishing} already dialling finish and record their verdicts.`,
    );
  }
  if (said.length === 0) return "Nothing was still running — this import had already finished.";
  if (!result.copy_stopped) said.push("Scan again asks for the rest.");
  return said.join(" ");
}

/** The title of that toast — *Stopping* only when something was. */
export function stopTitle(result: ImportStop): string {
  return result.copy_stopped || result.stopped > 0 || result.finishing > 0 ? "Stopping" : "Nothing to stop";
}
