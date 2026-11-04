/**
 * What the Sell dialog says above its tick.
 *
 * The preview's warnings come in the server's order (`selling.py`): skipped, unpriced, wanted
 * quantities, expected revenue, then the exit breaker's word. The skipped lines are the
 * skipped list's to say and the expected revenue is the Worth figure's, so those two go; the
 * rest are shown whole and all together — the exits warning comes last and is said nowhere
 * else before a run that cannot be undone.
 */
export function previewWarnings(warnings: readonly string[]): string[] {
  return warnings.filter((line) => {
    const lower = line.toLowerCase();
    return !lower.includes("skipped") && !lower.startsWith("expected revenue");
  });
}

/** Whether a tick may stay given: only while the run is still ready and can be sent. A
 *  blocker unmounts the box; a tick kept across that came back ticked and focused, and one
 *  Enter started the run. */
export function keepsArmed(confirmed: boolean, ready: boolean, canSubmit: boolean): boolean {
  return confirmed && ready && canSubmit;
}
