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
 *
 * **On a PC.** The copy on a server has no screen lock (D178, the owner, 2026-11-19: "in this
 * site we don't need the screen lock, keep this in the desktop app"): nobody chooses a PIN
 * there, and its server neither takes one nor draws the curtain.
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
  "authenticated" | "vault_required" | "screen_locked" | "screen_pin_set" | "user" | "on_a_server"
>;

export function gateFace(session: GateFacts): GateFace {
  if (!session.authenticated) return session.vault_required ? "vault" : "signin";
  if (session.screen_locked) return "screen-locked";
  // A PIN belongs to a person; a session with nobody behind it has nobody to own one. And it
  // belongs to the desktop app: on a server there is none to choose, and asking for one would
  // leave a person at a step the server refuses (D178).
  if (session.user && !session.screen_pin_set && !session.on_a_server) return "set-pin";
  return "app";
}

/**
 * What the vault step tells a person who cannot open the vault with what they have.
 *
 * `openers` is the API's answer (`vault_openers`): the people whose own sign-in opens it, by
 * name, told only to a sign-in the sign-in server has just accepted. The screen used to ask
 * for a key and say nothing else — to somebody who had never been given one, on the evening
 * the first person's session had ended and shut the vault behind them (2026-11-17).
 *
 * Two sentences, because they are two ways in: somebody else's sign-in, which costs a
 * message to a colleague, and the recovery key, which is shown once when the vault is made
 * and which most people at this step will not have.
 */
export function vaultHelp(openers: readonly string[] | undefined): {
  ask: string | null;
  key: string;
} {
  const names = openers ?? [];
  const theKey = "the vault's recovery key: the one shown once, when the vault was made.";
  if (names.length === 0) {
    return { ask: null, key: `Nobody's sign-in opens the vault now. It takes ${theKey}` };
  }
  const listed =
    names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`;
  const whom = names.length === 1 ? "them" : "one of them";
  return {
    ask: `${listed} can open the vault. Ask ${whom} to sign in here first, then sign in again.`,
    key: `Otherwise it takes ${theKey}`,
  };
}

/* ------------------------------------------------- one sign-in for both sites (D128) */

/** Where the browser goes to be vouched for by the sign-in server. A server's only. */
export const HANDOFF_START = "/api/v1/auth/handoff/start";

/** The mark, kept for the life of the tab, that this tab has already been sent once — or has
 *  already been signed in, which `Gate` marks the same way. */
export const HANDOFF_TRIED = "saba-center.handoff.tried";

/**
 * Whether a signed-out arrival is sent to the sign-in server by itself.
 *
 * Once per tab, and never in a circle. Somebody already signed in at the website should not
 * meet a second sign-in here, so the first arrival goes straight there. It does not go again:
 * not when it has just come back with a reason (`reason`), not when this tab was already sent
 * or already signed in (`tried` — which is what keeps *Sign out*, or a session that ran out,
 * from signing somebody straight back in), and not in the middle of a sign-in on the form
 * (`vaultRequired`). The button stays for whoever wants it.
 */
export function goesToTheSignInServer(facts: {
  offered: boolean | undefined;
  authenticated: boolean;
  vaultRequired: boolean;
  reason: string | null;
  tried: boolean;
}): boolean {
  if (!facts.offered || facts.authenticated || facts.vaultRequired) return false;
  return facts.reason === null && !facts.tried;
}

export type SigninNotice = {
  text: string;
  /** `info` where the form in front of the person is the way on; `bad` where it is not. */
  tone: "info" | "bad";
};

/**
 * What a hand-off that ended at the gate ended in, in words: the server's own closed list
 * (`auth.HANDOFF_REASONS`), which arrives as `/?signin=<reason>`. A word that is not on the
 * list gets the plain sentence — the address bar is something anybody can type into, so
 * nothing from it is ever shown as it came.
 */
export function signinNotice(reason: string | null | undefined): SigninNotice | null {
  if (!reason) return null;
  const onTheForm: Record<string, string> = {
    new_installation:
      "This installation is new. Sign in here the first time: it makes the vault and shows its recovery key, once.",
    vault_shut:
      "The vault is shut, and only a sign-in here opens it. Sign in here once; after that, coming from the website is enough.",
  };
  // Own keys only: `in` and a plain lookup also find `toString`, `constructor`, `__proto__`.
  if (Object.hasOwn(onTheForm, reason)) return { text: onTheForm[reason], tone: "info" };
  const refused: Record<string, string> = {
    expired: "That sign-in ran out. Try again.",
    denied:
      "Your account is not switched on for Saba Center. A team manager turns it on in the Admin Portal.",
    busy: "Too many sign-ins just now. Wait a minute, then try again.",
    suspended: "This account is suspended.",
    unknown_app: "The sign-in server does not know this app yet. Ask the platform's owner.",
    unreachable: "The sign-in server cannot be reached. Try again in a moment.",
    wait: "Too many failed sign-ins from here. Wait a few minutes, then try again.",
    switched_off: "This account has been switched off here. Ask its owner.",
  };
  return {
    text: Object.hasOwn(refused, reason) ? refused[reason] : "That did not work. Sign in here.",
    tone: "bad",
  };
}

/**
 * The PIN step, for a person who has been signed in and has no PIN yet (D113).
 *
 * Choosing a PIN asks for the account password. Somebody who came in from the website and has
 * never signed in on the form here has no password this app has seen (`password_known: false`,
 * D128), so asking would only ever say *wrong password*. They are told instead what to do — one
 * sign-in here, on the form — and offered the way out to it.
 */
export function pinStep(passwordKnown: boolean | undefined):
  | { kind: "choose" }
  | { kind: "form-first"; text: string } {
  if (passwordKnown !== false) return { kind: "choose" };
  return {
    kind: "form-first",
    text:
      "You came in from the website, so this app has not seen your password yet, and choosing a PIN asks for it. Sign out, then sign in here once with your email, password and code.",
  };
}
