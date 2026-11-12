/**
 * Which face the gate shows — read from `/auth/session` and nothing else.
 *
 * Pure, so the node tests hold the order the faces come in; `Gate.tsx` only draws what comes out
 * of here.
 *
 * **There is no face for device access** (D111, 2026-11-12). Until then a new PC opened on a
 * three-step wizard — this workstation, device access, ready — before anybody could sign in. The
 * operator asked for the app to open on signing in: the Administrator prompt `start.bat` shows
 * before it installs anything is the consent, nothing is withheld until somebody changes it, and
 * *My account → Device access* is where it is changed — beside *This PC*, which was the wizard's
 * first step.
 *
 * **A person with no screen-lock PIN chooses one before the app opens** (A3, 2026-11-12). Every
 * sign-in ends on the lock screen for a person who has a PIN (§217), so one without is a person
 * the curtain cannot cover. The operator asked for the PIN after sign-in, and for no second
 * factor of TG Sell's own: that is the Saba Center account's authenticator code (D113).
 */

import type { Session } from "../../api/client";

export type GateFace =
  /** No vault yet: the first run's own form. */
  | "setup"
  /** A password proven, the vault still shut: the vault key. */
  | "vault"
  /** A second factor owed. */
  | "code"
  /** People exist and this browser holds no session. */
  | "signin"
  /** A vault nobody has claimed: the vault key is still the whole sign-in (D55). */
  | "unlock"
  /** Signed in, and the curtain is drawn (D80). */
  | "screen-locked"
  /** Signed in as a person who has no screen-lock PIN yet: they choose one first. */
  | "set-pin"
  /** Signed in. */
  | "app";

export type GateFacts = Pick<
  Session,
  | "authenticated"
  | "initialised"
  | "vault_required"
  | "twofa_required"
  | "users_exist"
  | "screen_locked"
  | "screen_pin_set"
  | "user"
>;

export function gateFace(session: GateFacts): GateFace {
  if (!session.authenticated) {
    if (!session.initialised) return "setup";
    if (session.vault_required) return "vault";
    if (session.twofa_required) return "code";
    if (session.users_exist) return "signin";
    return "unlock";
  }
  if (session.screen_locked) return "screen-locked";
  // A PIN belongs to a person; the vault-key-only session of an unclaimed installation has
  // nobody to own one (D55).
  if (session.user && !session.screen_pin_set) return "set-pin";
  return "app";
}
