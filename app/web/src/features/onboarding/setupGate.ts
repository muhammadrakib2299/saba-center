/**
 * The guided setup's gate: what may be opened before a Telegram account and the proxy account
 * are connected (A4).
 *
 * The operator, 2026-11-12: *"after successfully login our system guide and setup whats need
 * before imports or something else. So user don't have any options setup first … First user
 * connect telegram account, then proxy account. After setup both then user click for imports or
 * go others pages — without set-up user can't do anything."*
 *
 * Read from `GET /onboarding`, the same facts the Dashboard's checklist reads from the tables —
 * an authorised seller account, a proxy account's identity — so it cannot be ticked by hand and
 * cannot disagree with the checklist. Only those two steps hold the app shut; importing,
 * verifying, prices and the first live sale are what the app is *for*, and the checklist keeps
 * pointing at them.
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

/** The pages open while setting up: setup itself, and the person's own account — their PIN,
 *  their sessions, signing out. */
export const OPEN_WHILE_SETTING_UP = ["/setup", "/account"] as const;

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
 *  **Finished once, finished** (D238). The server records the first moment both are connected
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

/** Where a page goes while setting up: ``null`` to stay, or ``"/setup"``. Nothing is redirected
 *  while the answer is not in yet — the shell waits instead of guessing. */
export function routeWhileSettingUp(pathname: string, state: SetupState | null): string | null {
  if (state === null || state.done) return null;
  const open = OPEN_WHILE_SETTING_UP.some(
    (page) => pathname === page || pathname.startsWith(`${page}/`),
  );
  return open ? null : "/setup";
}

/** Whether a rail item, a palette entry or a link is shut for now — by where it leads, its query
 *  string aside. */
export function lockedWhileSettingUp(to: string, state: SetupState | null): boolean {
  return routeWhileSettingUp(to.split("?")[0], state) !== null;
}
