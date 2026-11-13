/**
 * Which face the gate shows — read from `/auth/session` and nothing else.
 *
 * Pure, so the node tests hold the order the faces come in; `Gate.tsx` only draws what comes out
 * of here.
 *
 * **Every PC opens on signing in** (D115, 2026-11-12). There is no account of this app's own to
 * make first: a person signs in with their Saba MoBeLa account — email, password and the code
 * from their authenticator, checked by Saba Center — and the first sign-in on a new PC makes the
 * vault there. So the faces of the app's own sign-up (choosing an owner, the vault key on its
 * own, a second factor of Saba Center's own) are gone.
 *
 * **There is no face for device access** (D111). The Administrator prompt `start.bat` shows
 * before it installs anything is the consent; *My account → Device access* is where it changes.
 *
 * **A person with no screen-lock PIN chooses one before the app opens** (A3, D113). Every
 * sign-in ends on the lock screen for a person who has a PIN (§217), so one without is a person
 * the curtain cannot cover.
 */

import type { Session } from "../../api/client";

export type GateFace =
  /** Nobody signed in: the Saba MoBeLa account's email, password and code. */
  | "signin"
  /** A password proven, the vault still shut: the recovery key, or the previous password. */
  | "vault"
  /** Signed in, and the curtain is drawn (D80). */
  | "screen-locked"
  /** Signed in as a person who has no screen-lock PIN yet: they choose one first. */
  | "set-pin"
  /** Signed in. */
  | "app";

export type GateFacts = Pick<
  Session,
  "authenticated" | "vault_required" | "screen_locked" | "screen_pin_set" | "user"
>;

export function gateFace(session: GateFacts): GateFace {
  if (!session.authenticated) return session.vault_required ? "vault" : "signin";
  if (session.screen_locked) return "screen-locked";
  // A PIN belongs to a person; a session with nobody behind it has nobody to own one.
  if (session.user && !session.screen_pin_set) return "set-pin";
  return "app";
}
