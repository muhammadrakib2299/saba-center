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
 *
 * **Welcome back** (D208, the owner, 2026-11-22: closing the app and opening it again asked for
 * everything every time). A window that ticked *Keep me signed in* and was closed since opens on
 * the person's name and their PIN, not on the form. The server says so in `kept_sign_in`, read
 * from its own row every time — so the face is gone the moment the kept sign-in is.
 *
 * **A recovery key nobody said was saved is asked about** (D244, the review of the installed
 * app's first run, 2026-11-25). The key is shown once and kept nowhere, so a window that closed,
 * reloaded or crashed on *Save your recovery key* took it, and the next start went on to the PIN
 * as if nothing had happened. The server keeps that nobody has said it is saved, and tells an
 * owner (`recovery_key_unsaved`): they are asked as they come in, before the PIN.
 */

import type { Session } from "../../api/client";

export type GateFace =
  /** Nobody signed in, and this PC can sign in through the browser (D210): one button, and the
   *  form one click away. */
  | "browser"
  /** Nobody signed in: the Saba MoBeLa account's email and password, then the code (D207). */
  | "signin"
  /** Nobody signed in, and this window was asked to keep a sign-in: its PIN brings it back
   *  (D208). */
  | "welcome-back"
  /** A password proven, the vault still shut: the recovery key, or the previous password. */
  | "vault"
  /** Signed in, and the curtain is drawn (D80). */
  | "screen-locked"
  /** Signed in as an owner whose vault's newest recovery key nobody has said is saved (D244):
   *  they kept it after all, or they make a new one. */
  | "unsaved-key"
  /** Signed in as a person who has no screen-lock PIN yet: they choose one first. */
  | "set-pin"
  /** Signed in. */
  | "app";

export type GateFacts = Pick<
  Session,
  | "authenticated"
  | "vault_required"
  | "screen_locked"
  | "screen_pin_set"
  | "user"
  | "on_a_server"
  | "kept_sign_in"
  | "browser_sign_in_ready"
  | "recovery_key_unsaved"
>;

/**
 * `keyAsked`: this person has been asked about an unsaved recovery key since they came in, or
 * has been let into the app. The question is put once each time — at a sign-in, or when the
 * window is opened or reloaded — and never pulled over the app: a key made while the app is open
 * (D127) is its dialog's to hold, and drawing the gate there would take the dialog, and the key
 * it is showing, with it.
 */
export function gateFace(session: GateFacts, keyAsked = false): GateFace {
  if (!session.authenticated) {
    // Half-way through the form's vault step, the form's next screen is what is drawn: a kept
    // sign-in is not offered as a way round a step already begun.
    if (session.vault_required) return "vault";
    if (session.kept_sign_in) return "welcome-back";
    return session.browser_sign_in_ready ? "browser" : "signin";
  }
  if (session.screen_locked) return "screen-locked";
  // Before the PIN: the order the first run shows them in, key and then PIN.
  if (session.recovery_key_unsaved && !keyAsked) return "unsaved-key";
  // A PIN belongs to a person; a session with nobody behind it has nobody to own one. And it
  // belongs to the desktop app: on a server there is none to choose, and asking for one would
  // leave a person at a step the server refuses (D178).
  if (session.user && !session.screen_pin_set && !session.on_a_server) return "set-pin";
  return "app";
}

/**
 * Whether the person has been asked about an unsaved recovery key, after the gate has drawn
 * `face` (D244). Signed out, the next person in is asked afresh; let into the app, nobody is
 * asked again until then; anything else leaves it as it was. Pure, so the node tests hold the
 * rule `Gate.tsx`'s effect keeps.
 */
export function keyAskedNext(was: boolean, authenticated: boolean, face: GateFace | null): boolean {
  if (!authenticated) return false;
  if (face === "app") return true;
  return was;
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

/**
 * Where a person's access to Saba Center is switched on, said the same way wherever it is said
 * (the sign-in review's SI8): at the foot of the sign-in, in a refusal, and in the server's
 * own sentence for a switch that is off (`auth.NOT_SWITCHED_ON`). The Admin Portal's menu calls
 * the page *Users & permissions*, under *Administration*; the gateway's refusal called it *Team
 * Management*, which no page there is called, and the foot said only *the Admin Portal*.
 */
export const ACCESS_SWITCH =
  "A team manager switches Saba Center on for you in the Admin Portal, under Users & permissions.";

/**
 * The `?` on the sign-in form (the sign-in review's SI6): what the screen does not say. It said
 * who switches access on, which the foot says word for word under it. A person at the first
 * screen wants which account this is, what comes after the password, and, on a PC with no
 * vault yet, that this sign-in makes one and shows its recovery key once.
 */
export function signinHelp(initialised: boolean, place = "this PC"): string {
  const account =
    "Use the email and password of your sabamobela.com account. The code from your authenticator comes next.";
  if (initialised) return account;
  return `${account} This first sign-in on ${place} makes its vault, and shows its recovery key once, to save.`;
}

/** The `?` on *Sign in with Saba MoBeLa* (D210, SI6): where it goes, what to press there, and
 *  the way that stays in this window. The website's consent asks *Allow this app to sign in?*. */
export const BROWSER_HELP =
  "Your browser opens sabamobela.com. Sign in there if it asks, choose Allow, then come back to this window. Sign in with a password instead does it all here.";

/**
 * The line under *Keep me signed in* (D208; the sign-in review's SI7). It said *Next time, your
 * PIN opens the app* on every PC, and on a new one there is no PIN yet: it is chosen after the
 * sign-in, on a screen that did not say it was also this. `initialised` is whether this PC has a
 * vault, which its first sign-in makes; the browser face appears only once one does. A vault is
 * the PC's and a PIN is a person's: somebody new on a PC with a vault has none either, and was
 * told about theirs.
 */
export function keepNote(initialised: boolean): string {
  return initialised
    ? "Next time, a PIN opens the app instead of your password and code"
    : "Next time, the PIN you choose next opens the app";
}

/** The line under *Choose a PIN* (SI7): what it guards, and what else it does for a kept
 *  sign-in, which *Keep me signed in* has just promised. */
export const PIN_LEAD = "Locks the screen when you step away, and opens the app next time if you kept your sign-in";

/**
 * *Forgot password?* (the sign-in review's SI9). The password is reset on the website, never
 * here, and the link opens it in the system browser — which, with no mark on the link, looked
 * like a click that did nothing while a browser opened behind the window. `RESET_TIP` says where
 * it goes before the click; `resetNote` says what happened after it, and, where a vault exists,
 * what the next sign-in may ask. The person's own copy of the vault's key is under the old
 * password, so the form's next sign-in asks once for the recovery key or the previous password.
 * A browser sign-in may open it with this installation's copy instead (D210): *may*, not *will*.
 */
export const RESET_TIP = "Opens sabamobela.com in your browser";

export function resetNote(initialised: boolean, place: "this PC" | "this site"): string {
  const opened =
    "sabamobela.com opened in your browser. Reset your password there, then sign in here with the new one.";
  if (!initialised) return opened;
  return `${opened} After a reset, ${place} may ask once for the recovery key or your previous password.`;
}

/**
 * What the sign-in form's first screen still needs, and which field to put the caret in, or
 * `null` when it can be sent (the sign-in review's SI10). The button stays a button, as on the
 * website: a press with something missing is told what, rather than met with a control that
 * looks broken.
 *
 * The form leaves the checking to this (`noValidate`). The browser's own bubble used to stop
 * `rakib` or `rakib@` first, in the system's language, so the app's sentence never showed. And
 * Enter in the email field, with the password still empty, drew *Enter your password.* as a red
 * error with the caret left behind: it moves to the password now, with the line said plainly.
 * Something typed that is not an address is a mistake, and is said as one.
 */
export type SigninMissing = { text: string; field: "email" | "password"; tone: "info" | "bad" };

export function signinMissing(email: string, password: string): SigninMissing | null {
  const address = email.trim();
  const which = "Enter the email address of your Saba MoBeLa account.";
  if (!address) {
    return {
      text: password ? which : "Enter your email address and password.",
      field: "email",
      tone: "info",
    };
  }
  // Something on each side of an `@`, and no space: the shape of an address, no more.
  if (!/^\S+@\S+$/.test(address)) return { text: which, field: "email", tone: "bad" };
  if (!password) return { text: "Enter your password.", field: "password", tone: "info" };
  return null;
}

/**
 * The sign-in screen while the sign-in server is closed and this PC checks its own sign-ins:
 * local mode (**D261**, `services/local_mode.py`). What the screen says otherwise is all the
 * website's -- the Saba MoBeLa account, the authenticator code that comes next, the team
 * manager's switch, the browser's way in -- and none of it is so here, so each has its own
 * sentence. Whether local mode is on is the server's word (`Session.local_mode`).
 *
 * `usersExist` false is a PC nobody has signed in on. The person there is choosing an email and a
 * password, not being checked against any, so the password is typed twice (`repeatProblem`).
 */
export type LocalFace = {
  lead: string;
  /** the line above the form: why this screen is not the usual one, and what to type */
  note: string;
  /** the `?` */
  help: string;
  foot: string;
  /** nobody has signed in on this PC: the email and the password are being chosen */
  choosing: boolean;
};

export function localFace(usersExist: boolean): LocalFace {
  const why = "The sign-in server is not answering, so this PC checks the sign-in itself: local mode.";
  const foot = "Local mode ends by itself when the sign-in server answers again.";
  if (!usersExist) {
    return {
      lead: "Choose the email and password for this PC",
      note: `${why} Nobody has signed in here yet, so choose the email and password you will use. With the email of your Saba MoBeLa account, everything on this PC stays yours when the server is back.`,
      help: "This first sign-in makes this PC's vault and shows its recovery key once, to save. The password needs at least 10 characters, with a letter and a digit, and you will be the owner of this PC.",
      foot,
      choosing: true,
    };
  }
  return {
    lead: "Use the email and password of this PC",
    note: `${why} Sign in with the email and password you use on this PC. No code is asked.`,
    help: "The email you signed in with on this PC, and the password as it was the last time you signed in here. Nobody new can be added until the sign-in server answers again.",
    foot,
    choosing: false,
  };
}

/**
 * The password of a first sign-in in local mode, typed a second time. Nothing has that password
 * to check it against, and it becomes the one that opens this PC's vault: a slip of a key would
 * leave the recovery key as the only way back in.
 */
export function repeatProblem(
  password: string,
  again: string,
): { text: string; tone: "info" | "bad" } | null {
  if (!again) {
    return {
      text: "Type the password again, so a slip of a key cannot lock you out.",
      tone: "info",
    };
  }
  if (again !== password) return { text: "The two passwords are not the same.", tone: "bad" };
  return null;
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
    denied: `Your account is not switched on for Saba Center. ${ACCESS_SWITCH}`,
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
 * The words under *welcome back* (D208): how long this PC keeps the sign-in. A date, not a
 * count of days — "until 22 December" is what a person can hold in mind — and nothing at all
 * for a date that cannot be read.
 */
export function keptUntil(until: string | null | undefined, locale?: string): string | null {
  if (!until) return null;
  const when = new Date(until);
  if (Number.isNaN(when.getTime())) return null;
  const day = when.toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
  return `Kept signed in on this PC until ${day}.`;
}

/** Whether a refusal from `/auth/resume` means the kept sign-in is gone, and the form is the
 *  way in — as opposed to a wrong PIN, which leaves it standing for the next try. */
export function keptSignInEnded(code: string | null | undefined): boolean {
  return code === "auth.kept_sign_in_ended" || code === "auth.center_unreachable";
}

/**
 * How the code screen says a refusal (the sign-in review's SI2): by what another code would do.
 *
 * It used to draw every refusal as a wrong code: the six cells red and emptied, the sentence
 * under them, the caret back in the first cell. The website reads a team member's switch only
 * after the code is proven, so the likeliest refusal for a new member, *not switched on*, came
 * here, read as a wrong code, and invited another one, which met the same answer and spent
 * another code.
 *
 * - `wrong-code`: the code was wrong or used. Red cells, emptied, for the next code.
 * - `password`: the password stopped being right between the two screens. Back to it.
 * - `final`: nothing a code can change, the switch off or the account suspended. The cells stay
 *   neutral, the sentence stands above them, and another account is offered.
 * - `new-code`: the website revoked this PC (SI5), and the server has set it up as a new
 *   computer. The sentence stands above neutral cells: the next code signs it in as one.
 * - `try-again`: the sign-in server busy, out of reach or anything else. Said under neutral
 *   cells; the next code may well go through.
 */
export type CodeRefusal = {
  kind: "wrong-code" | "password" | "final" | "new-code" | "try-again";
  /** The cells are drawn red: for a wrong code only. */
  cellsInvalid: boolean;
};

export function codeRefusal(code: string | null | undefined): CodeRefusal {
  switch (code) {
    case "auth.code_invalid":
      return { kind: "wrong-code", cellsInvalid: true };
    case "auth.invalid_credentials":
      return { kind: "password", cellsInvalid: false };
    case "auth.not_switched_on":
    case "auth.center_refused":
      return { kind: "final", cellsInvalid: false };
    case "auth.installation_revoked":
      return { kind: "new-code", cellsInvalid: false };
    default:
      return { kind: "try-again", cellsInvalid: false };
  }
}

/**
 * What *Choose a PIN* still needs, in words, or `null` when it can be sent (the vault review's
 * A2). Its *Continue* was disabled until all three were right, and a press on it said nothing —
 * with the password field empty, nothing at all. The button stays a button, as on the sign-in
 * form, and a press is told what to do. A mismatch is also said under *Repeat PIN* as it is typed.
 */
export function pinMissing(
  typed: { pin: string; again: string; password: string },
  length: number,
): string | null {
  if (typed.pin.length !== length) return `Choose a ${length}-digit PIN.`;
  if (typed.again.length !== length) return "Type the PIN again under Repeat PIN.";
  if (typed.again !== typed.pin) return "The two PINs do not match.";
  if (!typed.password) return "Enter your password.";
  return null;
}

/**
 * What the vault step's *Unlock* still needs (A2): with the field empty it was a disabled button
 * that said nothing. A key shorter than eight characters is said under the field as it is typed,
 * so it is not said twice.
 */
export function vaultStepMissing(passphrase: string): string | null {
  return passphrase.trim() ? null : "Enter the recovery key, or the password you had before.";
}

/**
 * How long the vault step waits, in words (the vault review's A8). Its answer is the recovery key:
 * thirty characters fetched from a drawer, a USB stick or a file opened in Notepad. The step used
 * to fall back to the sign-in form five minutes after the password, with nothing said, and the
 * password and a new code were owed again. It waits thirty minutes now, and says until when.
 * `until` is the session's `vault_pending_until`; a time that cannot be read is not said.
 */
export function vaultStepWaits(until: string | null | undefined, locale?: string): string | null {
  if (!until) return null;
  const when = new Date(until);
  if (Number.isNaN(when.getTime())) return null;
  const time = when.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
  return `This step waits for you until ${time}. After that, you sign in again.`;
}

/**
 * Said on the sign-in form when the vault step went without being answered (A8): it ran out, or a
 * restart or a locked vault ended it meanwhile. Not after *Use another account*, which is the
 * person's own choice. The form used to appear in the step's place with no word at all.
 */
export const VAULT_STEP_ENDED =
  "The vault step ended before the vault was opened. Sign in again, and have the recovery key or your previous password ready.";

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
