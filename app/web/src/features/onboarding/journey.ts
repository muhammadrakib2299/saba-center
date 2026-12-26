/**
 * The first run, as one journey a person can see from its first screen to its last.
 *
 * The operator, 2026-11-13: *"when user click to open our software how we present the workflows
 * nicely … clean and professional … need show the full workflows."* Before this, each screen
 * drew its own partial step strip — one step at sign-in, two at the vault, none at the PIN — and
 * the setup was a page inside the app with a padlocked rail, so nobody could see where the road
 * went or how much of it was left. Now every first-run screen draws the same five steps:
 *
 *   Sign in → Secure → Telegram → Proxy → Ready
 *
 * *Secure* covers the vault, the recovery key and the PIN — the things that make this PC's copy
 * safe. *Telegram* and *Proxy* are the two connections nothing else works without (A4).
 * *Ready* is the hand-off into the app.
 *
 * Pure, so the node tests hold the order; the screens only draw what comes out of here.
 */

export const JOURNEY = [
  { key: "signin", label: "Sign in" },
  { key: "secure", label: "Secure" },
  { key: "telegram", label: "Telegram" },
  { key: "proxy", label: "Proxy" },
  { key: "ready", label: "Ready" },
] as const;

export type JourneyKey = (typeof JOURNEY)[number]["key"];

/** Zero-based position of a step — what the step strip calls `current`. */
export function journeyIndex(key: JourneyKey): number {
  return JOURNEY.findIndex((step) => step.key === key);
}

/** Where the setup half of the journey stands, from the two connections. A setup that is done
 *  stands at *Ready*, whatever has dropped since (D243): with Ready left on the screen, an account
 *  signed out at Telegram's end took the person back to *Connect Telegram*. */
export function setupStep(state: { telegram: boolean; proxy: boolean; done?: boolean }): JourneyKey {
  if (state.done) return "ready";
  if (!state.telegram) return "telegram";
  if (!state.proxy) return "proxy";
  return "ready";
}
