/**
 * The guided setup's gate: whether the journey is drawn in place of the shell (A4, D118).
 *
 * The operator, 2026-11-12: *"after successfully login our system guide and setup whats need
 * before imports or something else. So user don't have any options setup first … First user
 * connect telegram account, then proxy account. After setup both then user click for imports or
 * go others pages — without set-up user can't do anything."*
 *
 * Read from `GET /onboarding`, the same facts the Dashboard's checklist reads from the tables —
 * an authorised seller account, a proxy account — so it cannot be ticked by hand and cannot
 * disagree with the checklist. Only those two steps hold the app shut; importing, verifying,
 * prices and the first live sale are what the app is *for*, and the checklist keeps pointing at
 * them. Until both have been in once, the shell does not draw at all (D118, D243), so no page
 * needs sending anywhere: the padlocked rail and the redirect to `/setup` that stood here since
 * D114 could never be reached and are gone. *My account* stays in reach from the journey's top
 * bar.
 *
 * Pure, so the node tests hold it; the shell only acts on what comes out of here. The screens
 * enforce it, not the server: what the server refuses for want of an exit it refuses already
 * (D99), and a program holding a key is not a person to guide.
 *
 * **Not on a server** (D197). The owner, 2026-11-20, of `center.sabamobela.com`: *"don't need
 * mendatory this workflow connect telegram, remove this for center.sabamobela.com — keep
 * optional"*. Telegram work runs on the desktops (D182), so the copy on a server holds nothing
 * shut: both connections stay on the Dashboard's checklist and on Connects, to be made if wanted.
 */

import type { Onboarding } from "../../api/client";

export type SetupState = {
  /** A Telegram account the app sells from is connected (signed in). */
  telegram: boolean;
  /** A proxy account — kookeey or NodeMaven — is connected. */
  proxy: boolean;
  /** Both, now or once before on this installation: the app is open. */
  done: boolean;
};

/** ``null`` until the answer is in. On a server ``done`` is always true: the two connections are
 *  reported as they are, and hold nothing shut (D197).
 *
 *  **Finished once, finished** (D243). The server records the first moment both are connected
 *  (``setup_done_at``). Asked only "are both connected now?", a working app was taken away and
 *  the journey drawn again within thirty seconds of a connection dropping — the only Telegram
 *  account signed out, the proxy account disconnected. A connection lost after the setup is
 *  each step's own fact, and the Dashboard's checklist and the bell report it. */
export function setupState(
  onboarding: Onboarding | undefined,
  onAServer = false,
): SetupState | null {
  if (!onboarding) return null;
  const done = (key: string) => onboarding.steps.find((step) => step.key === key)?.done ?? false;
  const telegram = done("seller");
  const proxy = done("proxy");
  const finishedBefore = Boolean(onboarding.setup_done_at);
  return { telegram, proxy, done: onAServer || finishedBefore || (telegram && proxy) };
}

/** Whether the shell waits for an answer it has not had: asked once the first read of
 *  `GET /onboarding` has finished, so a ``null`` state then means the read failed.
 *
 *  Drawing the shell on a failed read opened every page, unguarded, until a later poll answered
 *  (the setup review's S11), so on a PC the app waits instead. Not on a server, where the setup
 *  holds nothing shut (D197). Not for a temporary password either: that is refused this read
 *  like every other but the account's, and the shell takes the person to My account to choose a
 *  new one. And not where this browser has seen the setup finished: finished once is finished
 *  (D243), and one failed read held a working app at *Setup not checked*. */
export function waitsForSetup(
  state: SetupState | null,
  {
    onAServer,
    mustChangePassword,
    finishedHere = false,
  }: { onAServer: boolean; mustChangePassword: boolean; finishedHere?: boolean },
): boolean {
  return state === null && !onAServer && !mustChangePassword && !finishedHere;
}

const FINISHED_KEY = "tgsell.setup.finished";

/** Whether this browser has had an answer that says the setup was finished. */
export function finishedHere(): boolean {
  try {
    return localStorage.getItem(FINISHED_KEY) === "1";
  } catch {
    return false;
  }
}

/** Keeps that answer. The server's own record is the one that counts; this is for the day it
 *  cannot be asked. */
export function rememberFinished(onboarding: Onboarding | undefined): void {
  if (!onboarding?.setup_done_at) return;
  try {
    localStorage.setItem(FINISHED_KEY, "1");
  } catch {
    // A browser that keeps nothing is asked again.
  }
}

/** Whether the Dashboard draws the getting-started checklist.
 *
 *  *Hide* puts away the steps still to be done. It does not put away a connection that was in
 *  and is lost: D243 keeps the app open then, because the checklist and the bell report it. */
export function checklistShown(
  onboarding: Onboarding | undefined,
  { hidden, asked }: { hidden: boolean; asked: boolean },
): boolean {
  if (!onboarding) return false;
  if (onboarding.complete) return asked && !hidden;
  const state = setupState(onboarding);
  const lost = Boolean(onboarding.setup_done_at) && !(state?.telegram && state.proxy);
  return lost || !hidden;
}
