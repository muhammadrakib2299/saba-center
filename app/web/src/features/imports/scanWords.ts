/**
 * The health scan's words and numbers — the one line over the panel, and what a stop said —
 * kept out of the components so they can be held to their exact words on Node, without a DOM.
 */

import type { ImportPreview, ImportRescan, ImportScan, ImportStop } from "../../api/client";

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

/** What *Scan again* did: the toast's title and its line. Pressed twice it used to queue every
 *  account a second time, and said the same both times. */
export function rescanSaid(result: ImportRescan): { title: string; body: string } {
  const waiting = result.already_queued;
  if (result.verify_queued === 0) {
    return waiting > 0
      ? { title: "Already being checked", body: `${count(waiting, "account")} still in the queue.` }
      : { title: "Nothing to check", body: "No account of this import can be dialled." };
  }
  const rest = waiting > 0 ? ` ${waiting} more ${waiting === 1 ? "is" : "are"} in the queue already.` : "";
  return {
    title: "Scan queued",
    body: `${count(result.verify_queued, "account")} will be checked again.${rest}`,
  };
}

/** The line about accounts somebody else is signed in to as well. Empty when there are none. */
export function sharedSaid(scan: Pick<ImportScan, "shared"> | undefined): string {
  const shared = scan?.shared ?? 0;
  if (shared === 0) return "";
  return (
    `${count(shared, "account")} ${shared === 1 ? "has" : "have"} another device signed in: ` +
    (shared === 1
      ? "somebody may be using it, and some buyers refuse it"
      : "somebody may be using them, and some buyers refuse them")
  );
}

/** The pairs of a folder that a person has to look at: they would be held aside. */
export function needsALook(
  preview: Pick<ImportPreview, "orphans" | "incomplete" | "unreadable"> &
    Partial<Pick<ImportPreview, "two_numbers">>,
): number {
  return (
    preview.orphans + preview.incomplete + preview.unreadable + (preview.two_numbers ?? 0)
  );
}

/** Where the pairs a stopped copy never took are now — which depends on whose files they
 *  were (review I4). It said *the folder is untouched* for every import, and for a delivery
 *  sent to the app that was not true: the app had unpacked it, and removed it with the stop.
 *  A delivery is kept now, and the sentence says where. */
const WHERE_THE_REST_IS: Record<ImportStop["source"], string> = {
  folder: "the folder is untouched.",
  delivery:
    "the delivery is kept, back on its card above — Accept it again to import the rest.",
  archive: "the .zip is untouched — import it again for the rest.",
};

/** The toast after *Stop importing*: what stopped, what is still finishing, and what to press
 *  for the rest — one sentence each, none of them a promise about work that is still running. */
export function stopSaid(result: ImportStop): string {
  const said: string[] = [];
  if (result.copy_stopped) {
    said.push(
      `The copy stops after the pair it is on — what was copied stays, unverified; ${WHERE_THE_REST_IS[result.source] ?? WHERE_THE_REST_IS.folder}`,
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
