import assert from "node:assert/strict";
import { test } from "node:test";

import { gateFace, vaultHelp } from "./gateFace.ts";

const signedOut = {
  authenticated: false,
  vault_required: false,
  screen_locked: false,
  screen_pin_set: false,
  user: null,
};

test("every PC opens on signing in — there is no account of the app's own to make first (D115)", () => {
  assert.equal(gateFace(signedOut), "signin");
});

test("a password proven with the vault still shut asks for the recovery key next", () => {
  assert.equal(gateFace({ ...signedOut, vault_required: true }), "vault");
});

test("a PC ready for browser sign-in shows the browser face", () => {
  assert.equal(gateFace({ ...signedOut, browser_sign_in_ready: true }), "browser");
});

test("a PC not ready shows the form", () => {
  assert.equal(gateFace({ ...signedOut, browser_sign_in_ready: false }), "signin");
  assert.equal(gateFace({ ...signedOut, browser_sign_in_ready: undefined }), "signin");
});

/* ------------------------------------------------- welcome back (D208) */

import { keptSignInEnded, keptUntil } from "./gateFace.ts";

const kept = { name: "Pat Owner", email: "pat@example.test", pin_set: true, until: "2026-12-23T09:00:00.000Z" };

test("a window that kept a sign-in opens on welcome back, not on the form", () => {
  assert.equal(gateFace({ ...signedOut, kept_sign_in: kept }), "welcome-back");
  // None kept, and an answer from before the field existed: the form, as it was.
  assert.equal(gateFace({ ...signedOut, kept_sign_in: null }), "signin");
  assert.equal(gateFace({ ...signedOut, kept_sign_in: undefined }), "signin");
});

test("a vault step already begun on the form is not side-stepped by a kept sign-in", () => {
  assert.equal(gateFace({ ...signedOut, vault_required: true, kept_sign_in: kept }), "vault");
});

test("signed in, a kept sign-in changes nothing", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person, screen_pin_set: true, kept_sign_in: kept };
  assert.equal(gateFace(signedIn), "app");
  assert.equal(gateFace({ ...signedIn, screen_locked: true }), "screen-locked");
});

test("welcome back says until when, as a date", () => {
  assert.equal(keptUntil(kept.until, "en-GB"), "Kept signed in on this PC until 23 December 2026.");
  assert.equal(keptUntil(null), null);
  assert.equal(keptUntil("not a date"), null);
});

test("only an ended kept sign-in sends the window back to the form", () => {
  assert.equal(keptSignInEnded("auth.kept_sign_in_ended"), true);
  assert.equal(keptSignInEnded("auth.center_unreachable"), true);
  // A wrong PIN leaves it standing for the next try.
  assert.equal(keptSignInEnded("auth.invalid_credentials"), false);
  assert.equal(keptSignInEnded(undefined), false);
});

test("signed in, it is the app — unless the screen is locked", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person, screen_pin_set: true };
  assert.equal(gateFace(signedIn), "app");
  assert.equal(gateFace({ ...signedIn, screen_locked: true }), "screen-locked");
});

test("a person with no screen-lock PIN chooses one before the app opens", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person };
  assert.equal(gateFace({ ...signedIn, screen_pin_set: false }), "set-pin");
  assert.equal(gateFace({ ...signedIn, screen_pin_set: true }), "app");
  // Locked comes first: a locked screen has a PIN by definition.
  assert.equal(gateFace({ ...signedIn, screen_pin_set: true, screen_locked: true }), "screen-locked");
});

test("a session with nobody behind it is never asked for a PIN", () => {
  assert.equal(gateFace({ ...signedOut, authenticated: true, user: null }), "app");
});

test("on a server nobody chooses a PIN: the screen lock is the desktop app's (D178)", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person, on_a_server: true };
  // Without a PIN, and with one left from before: the app, both times.
  assert.equal(gateFace({ ...signedIn, screen_pin_set: false }), "app");
  assert.equal(gateFace({ ...signedIn, screen_pin_set: true }), "app");
  // On a PC, and for an answer from before the field existed, it is asked for as it was.
  assert.equal(gateFace({ ...signedIn, on_a_server: false, screen_pin_set: false }), "set-pin");
  assert.equal(gateFace({ ...signedIn, on_a_server: undefined, screen_pin_set: false }), "set-pin");
});

// The vault step, for a person who cannot open the vault with what they have. On 2026-11-17
// the screen asked for a key and said nothing else, to somebody who had never been given one:
// what would have opened it was the first person signing in.

test("the vault step says whose sign-in opens the vault, and what to do about it", () => {
  assert.deepEqual(vaultHelp(["Pat First"]), {
    ask: "Pat First can open the vault. Ask them to sign in here first, then sign in again.",
    key: "Otherwise it takes the vault's recovery key: the one shown once, when the vault was made.",
  });
});

test("with several people it asks for one of them", () => {
  assert.equal(
    vaultHelp(["Pat First", "second.person"]).ask,
    "Pat First or second.person can open the vault. Ask one of them to sign in here first, then sign in again.",
  );
  assert.equal(
    vaultHelp(["Pat First", "second.person", "Sam Third"]).ask,
    "Pat First, second.person or Sam Third can open the vault. Ask one of them to sign in here first, then sign in again.",
  );
});

test("when nobody's sign-in opens it, it says only the recovery key does", () => {
  assert.deepEqual(vaultHelp([]), {
    ask: null,
    key: "Nobody's sign-in opens the vault now. It takes the vault's recovery key: the one shown once, when the vault was made.",
  });
  // An answer from before the field existed is one with nobody named.
  assert.deepEqual(vaultHelp(undefined), vaultHelp([]));
});

/* ------------------------------------------------- one sign-in for both sites (D128) */

import { goesToTheSignInServer, signinNotice } from "./gateFace.ts";

const arriving = { offered: true, authenticated: false, vaultRequired: false, reason: null, tried: false };

test("a signed-out arrival on a server is sent to the sign-in server by itself", () => {
  assert.equal(goesToTheSignInServer(arriving), true);
});

test("a PC, which offers no hand-off, sends nobody anywhere", () => {
  assert.equal(goesToTheSignInServer({ ...arriving, offered: false }), false);
  assert.equal(goesToTheSignInServer({ ...arriving, offered: undefined }), false);
});

test("it never goes in a circle: not back with a reason, and not twice in one tab", () => {
  assert.equal(goesToTheSignInServer({ ...arriving, reason: "vault_shut" }), false);
  assert.equal(goesToTheSignInServer({ ...arriving, reason: "anything typed into the address" }), false);
  // Which is also what keeps Sign out from signing somebody straight back in.
  assert.equal(goesToTheSignInServer({ ...arriving, tried: true }), false);
});

test("somebody signed in, or in the middle of the form's vault step, is left where they are", () => {
  assert.equal(goesToTheSignInServer({ ...arriving, authenticated: true }), false);
  assert.equal(goesToTheSignInServer({ ...arriving, vaultRequired: true }), false);
});

test("every reason the server can end a hand-off with is said in words", () => {
  // `auth.HANDOFF_REASONS`, kept in step by hand: a reason added there without words here
  // would read as the plain sentence, which this test would then show.
  const reasons = [
    "expired", "denied", "busy", "suspended", "unknown_app", "unreachable", "wait",
    "new_installation", "switched_off", "vault_shut",
  ];
  const plain = signinNotice("failed").text;
  for (const reason of reasons) {
    const notice = signinNotice(reason);
    assert.ok(notice.text.length > 10, reason);
    assert.notEqual(notice.text, plain, reason);
    // A key is shown as words. (`suspended` is its own word; the keys with a `_` are not.)
    if (reason.includes("_")) assert.ok(!notice.text.includes(reason), reason);
  }
});

test("a reason the server no longer gives reads as the plain sentence", () => {
  // `first_time` was a refusal while the hand-off made nobody; it makes people now (D128).
  assert.equal(signinNotice("first_time").text, signinNotice("failed").text);
});

test("where the form is the way on it says so, and is not drawn as a refusal", () => {
  for (const reason of ["new_installation", "vault_shut"]) {
    const notice = signinNotice(reason);
    assert.equal(notice.tone, "info");
    assert.match(notice.text, /Sign in here/);
  }
  assert.equal(signinNotice("denied").tone, "bad");
});

test("nothing typed into the address bar is shown as it came", () => {
  const typed = "<b>your password is wrong</b>";
  assert.equal(signinNotice(typed).text, signinNotice("failed").text);
  assert.equal(signinNotice(null), null);
  assert.equal(signinNotice(""), null);
});

import { pinStep } from "./gateFace.ts";

test("somebody whose password this app has never seen is told to sign in on the form once", () => {
  // Made by the hand-off (D128): the PIN asks for a password, and there is none here yet.
  const step = pinStep(false);
  assert.equal(step.kind, "form-first");
  assert.match(step.text, /website/);
  assert.match(step.text, /[Ss]ign in here once/);
});

test("everybody else chooses their PIN as before", () => {
  assert.equal(pinStep(true).kind, "choose");
  // An answer from before the field existed is somebody whose password is known.
  assert.equal(pinStep(undefined).kind, "choose");
});

test("a word that names something every object has is not a reason either", () => {
  // `reason in {...}` is true for `toString`, `constructor` and `__proto__`: an address-bar
  // value must never reach a lookup that answers with a function.
  for (const typed of ["toString", "constructor", "__proto__", "hasOwnProperty"]) {
    const notice = signinNotice(typed);
    assert.equal(typeof notice.text, "string", typed);
    assert.equal(notice.text, signinNotice("failed").text, typed);
  }
});

/* ------------------------------------- a recovery key nobody said was saved (D244) */

const owner = { id: 1, username: "pat", role: "owner" };
const ownerIn = { ...signedOut, authenticated: true, user: owner, screen_pin_set: true };
const unsaved = "2026-11-25T09:30:00.000Z";

test("an owner whose recovery key was never said saved is asked about it as they come in", () => {
  assert.equal(gateFace({ ...ownerIn, recovery_key_unsaved: unsaved }), "unsaved-key");
  // Before the PIN, the order the first run shows them in.
  assert.equal(gateFace({ ...ownerIn, screen_pin_set: false, recovery_key_unsaved: unsaved }), "unsaved-key");
  // Nothing waiting, and an answer from before the field existed: as it was.
  assert.equal(gateFace({ ...ownerIn, recovery_key_unsaved: null }), "app");
  assert.equal(gateFace({ ...ownerIn, recovery_key_unsaved: undefined }), "app");
});

test("a locked screen comes first, and nobody signed out is asked anything about a key", () => {
  assert.equal(gateFace({ ...ownerIn, screen_locked: true, recovery_key_unsaved: unsaved }), "screen-locked");
  assert.equal(gateFace({ ...signedOut, recovery_key_unsaved: unsaved }), "signin");
});

test("once asked, the question does not take the app away again", () => {
  // A key made while the app is open (D127) is its dialog's to hold: drawing the gate over the
  // app would take the dialog, and the very key it is showing, with it.
  assert.equal(gateFace({ ...ownerIn, recovery_key_unsaved: unsaved }, true), "app");
  assert.equal(
    gateFace({ ...ownerIn, screen_pin_set: false, recovery_key_unsaved: unsaved }, true),
    "set-pin",
  );
});

import { unsavedKeyLead } from "./recoveryKey.ts";

test("the question names the key by the minute it was made, the minute its file and printout carry", () => {
  assert.equal(
    unsavedKeyLead("2026-11-25T09:30:00.000Z", "en-GB", "Asia/Dhaka"),
    "The one made on 25 November 2026 at 15:30 GMT+6 was not marked saved, and it is not shown again.",
  );
  // Two keys made the same day are two keys: the likeliest next step after a key is seen is a
  // new one that same day, and a printout of the dead one said the same date (the second review
  // of the vault work).
  assert.notEqual(
    unsavedKeyLead("2026-11-25T09:30:00.000Z", "en-GB", "UTC"),
    unsavedKeyLead("2026-11-25T09:47:00.000Z", "en-GB", "UTC"),
  );
  assert.equal(unsavedKeyLead(null), "The last one made was not marked saved, and it is not shown again.");
  assert.equal(unsavedKeyLead("not a date"), unsavedKeyLead(null));
});

/* -------------------- whether the person has been asked, as the gate keeps it (D244) */

import { keyAskedNext } from "./gateFace.ts";

test("asked once each time somebody comes in: reset at sign-out, set on reaching the app", () => {
  // Signed out: the next person in is asked afresh, whatever was so before.
  assert.equal(keyAskedNext(true, false, "signin"), false);
  assert.equal(keyAskedNext(true, false, null), false);
  // Let into the app: not asked again until then.
  assert.equal(keyAskedNext(false, true, "app"), true);
  // On the question itself, the PIN or the lock screen: left as it was.
  for (const face of ["unsaved-key", "set-pin", "screen-locked", null]) {
    assert.equal(keyAskedNext(false, true, face), false, face);
    assert.equal(keyAskedNext(true, true, face), true, face);
  }
});

test("never pulled over the app: once there, a key made in its dialog draws no question", () => {
  // In the app, an owner makes a new key and closes its dialog: the session now says unsaved.
  let asked = keyAskedNext(false, true, gateFace(ownerIn, false));
  assert.equal(asked, true);
  const later = { ...ownerIn, recovery_key_unsaved: unsaved };
  assert.equal(gateFace(later, asked), "app");
  asked = keyAskedNext(asked, true, gateFace(later, asked));
  assert.equal(gateFace(later, asked), "app");
  // Signed out and in again: asked, before the app.
  asked = keyAskedNext(asked, false, "signin");
  assert.equal(gateFace(later, asked), "unsaved-key");
});

test("the gate keeps keyAsked by that rule, from the face it draws", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  assert.match(gate, /const faceNow = state !== undefined \? gateFace\(state, keyAsked\) : null;/);
  assert.match(gate, /setKeyAsked\(\(was\) => keyAskedNext\(was, authenticated, faceNow\)\)/);
  assert.match(gate, /\[authenticated, faceNow\]/);
});

/* ------------------------------------- a button stays a button (the vault review's A2) */

import { pinMissing, vaultStepMissing } from "./gateFace.ts";

test("Choose a PIN says what is missing, rather than a Continue that does nothing", () => {
  const typed = (pin, again, password) => pinMissing({ pin, again, password }, 5);
  assert.equal(typed("", "", ""), "Choose a 5-digit PIN.");
  assert.equal(typed("123", "", "secret"), "Choose a 5-digit PIN.");
  assert.equal(typed("12345", "", "secret"), "Type the PIN again under Repeat PIN.");
  assert.equal(typed("12345", "123", "secret"), "Type the PIN again under Repeat PIN.");
  assert.equal(typed("12345", "12346", "secret"), "The two PINs do not match.");
  assert.equal(typed("12345", "12345", ""), "Enter your password.");
  assert.equal(typed("12345", "12345", "secret"), null);
});

test("Unlock says what to type into an empty field; a short one is said under the field", () => {
  assert.equal(vaultStepMissing(""), "Enter the recovery key, or the password you had before.");
  assert.equal(vaultStepMissing("   "), vaultStepMissing(""));
  assert.equal(vaultStepMissing("short"), null);
  assert.equal(vaultStepMissing("ABCDE-FGHJK"), null);
});

/* --------------------------------- the vault step waits, and keeps a wrong answer (A8) */

import { readFileSync } from "node:fs";

import { VAULT_STEP_ENDED, vaultStepWaits } from "./gateFace.ts";

test("the vault step says until when it waits, by the server's own moment", () => {
  const until = "2026-11-25T14:35:00.000Z";
  const said = vaultStepWaits(until, "en-GB");
  const time = new Date(until).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  assert.equal(said, `This step waits for you until ${time}. After that, you sign in again.`);
  // Nothing to say is said as nothing, never as a wrong time.
  assert.equal(vaultStepWaits(null), null);
  assert.equal(vaultStepWaits(undefined), null);
  assert.equal(vaultStepWaits("not a time"), null);
});

test("a vault step that went unanswered is named on the form it falls back to", () => {
  assert.match(VAULT_STEP_ENDED, /^The vault step ended before the vault was opened\./);
  assert.match(VAULT_STEP_ENDED, /Sign in again/);
  assert.match(VAULT_STEP_ENDED, /recovery key or your previous password/);
});

test("a wrong answer on the vault step stays in the field, selected, for one character to be put right", () => {
  // TSX, which `node --test` does not run: read the source, as recoveryKey.test.mjs does.
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function VaultScreen(")[1].split("\nfunction ")[0];
  const onError = screen.split("onError: (err) => {")[1].split("\n    },\n")[0];
  // Emptied only for a sign-in that ran out (409), and the form says that one ended.
  const [expired, wrong] = onError.split("return;");
  assert.match(expired, /err\.problem\.status === 409/);
  assert.match(expired, /setPassphrase\(""\)/);
  assert.doesNotMatch(wrong, /setPassphrase/);
  assert.match(wrong, /field\.current\?\.select\(\)/);
  // The time it waits is under the form, and leaving on purpose is not taken for running out.
  assert.match(screen, /footer=\{waits \?/);
  assert.match(screen, /onSignOut=\{onLeave\}/);
  assert.match(gate, /vaultStep === "ended"\s*\?\s*\{ text: VAULT_STEP_ENDED/);
});

/* ------------------------- a refusal after the code is not a wrong code (the review's SI2) */

import { codeRefusal } from "./gateFace.ts";

test("only a wrong code is drawn as one: red cells, emptied, for another code", () => {
  assert.deepEqual(codeRefusal("auth.code_invalid"), { kind: "wrong-code", cellsInvalid: true });
});

test("a switch that is off is final: neutral cells, the sentence above them, another account offered", () => {
  // The website reads the switch only after a right code; another code meets the same answer.
  for (const code of ["auth.not_switched_on", "auth.center_refused"]) {
    assert.deepEqual(codeRefusal(code), { kind: "final", cellsInvalid: false }, code);
  }
});

test("a PC the website revoked is set up anew, and the next code signs it in (SI5)", () => {
  // Not a wrong code, and not final: the server has made the new key the website asked for.
  assert.deepEqual(codeRefusal("auth.installation_revoked"), { kind: "new-code", cellsInvalid: false });
});

test("a password that stopped being right goes back to it", () => {
  assert.deepEqual(codeRefusal("auth.invalid_credentials"), { kind: "password", cellsInvalid: false });
});

test("a sign-in server that is busy or out of reach says so under neutral cells", () => {
  for (const code of ["auth.rate_limited", "auth.center_unreachable", "network.unreachable", undefined, null]) {
    assert.deepEqual(codeRefusal(code), { kind: "try-again", cellsInvalid: false }, String(code));
  }
});

test("the code screen draws a final refusal above the cells and leaves them neutral", () => {
  // TSX, which `node --test` does not run: read the source, as the tests above do.
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function SignInScreen(")[1].split("\nfunction ")[0];
  assert.match(screen, /codeRefusal\(problem\?\.code\)/);
  assert.match(screen, /invalid=\{codeProblem\?\.cellsInvalid === true\}/);
  assert.match(screen, /Use another account/);
  assert.doesNotMatch(screen, /invalid=\{!!error\}/);
});

/* ------------------------- one name for where access is switched on (the review's SI8) */

import { ACCESS_SWITCH } from "./gateFace.ts";
import { deviceSignInMessage } from "./deviceSignIn.ts";

test("where access is switched on has one name, the Admin Portal's own", () => {
  // The Admin Portal's menu calls the page *Users & permissions*; no page there is called
  // *Team Management*, which is what the gateway's refusal said.
  assert.match(ACCESS_SWITCH, /in the Admin Portal, under Users & permissions\.$/);
  assert.match(signinNotice("denied").text, /Admin Portal, under Users & permissions/);
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const footer = gate.split("function AccessFooter(")[1].split("\nfunction ")[0];
  assert.match(footer, /ACCESS_SWITCH/);
  for (const words of [ACCESS_SWITCH, signinNotice("denied").text, gate]) {
    assert.doesNotMatch(words, /Team Management/);
  }
});

test("a browser sign-in that came back denied says both things it can mean", () => {
  // `access_denied` is the person's own *Deny*, and an account that is not switched on.
  const said = deviceSignInMessage("denied");
  assert.match(said, /declined in the browser/);
  assert.match(said, /not switched on for Saba Center/);
});

/* ---------------------------------- the ? opens, and says something new (the review's SI6) */

import { BROWSER_HELP, signinHelp } from "./gateFace.ts";

test("the sign-in's help says what the screen does not, never the foot again", () => {
  for (const help of [signinHelp(true), signinHelp(false), BROWSER_HELP]) {
    assert.notEqual(help, ACCESS_SWITCH);
    assert.doesNotMatch(help, /Admin Portal/);
  }
  // Which account, and what comes after the password.
  assert.match(signinHelp(true), /sabamobela\.com account/);
  assert.match(signinHelp(true), /code from your authenticator comes next/);
  // On a PC with no vault yet, what the first sign-in does: the recovery key, once.
  assert.match(signinHelp(false), /recovery key/);
  assert.doesNotMatch(signinHelp(true), /recovery key/);
  // The browser face: where to go, what to press, and the way that stays here.
  assert.match(BROWSER_HELP, /Allow/);
  assert.match(BROWSER_HELP, /Sign in with a password instead/);
});

test("the sign-in faces use that help, not a copy of their foot", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  // One screen draws both ways in since 2026-12-09: the browser's help where its button is.
  assert.match(gate, /<JourneyHelp tip=\{browser \? BROWSER_HELP : signinHelp\(initialised, place\)\} \/>/);
  assert.doesNotMatch(gate, /turns on access for you/);
});

/* ------------------------- Keep me signed in promises no PIN that is not there (SI7) */

import { PIN_LEAD, keepNote } from "./gateFace.ts";

test("on a new PC, Keep me signed in speaks of the PIN chosen next, not one already had", () => {
  assert.doesNotMatch(keepNote(false), /your PIN/);
  assert.match(keepNote(false), /the PIN you choose next/);
  // Where a sign-in has happened before, it says what the PIN stands in for.
  // A second person on a PC that has a vault has no PIN yet either: nothing says they do.
  assert.doesNotMatch(keepNote(true), /your PIN/);
  assert.match(keepNote(true), /a PIN opens the app/);
  assert.match(keepNote(true), /password and code/);
});

test("Choose a PIN says it also opens the app next time, for a kept sign-in", () => {
  assert.match(PIN_LEAD, /^Locks the screen when you step away/);
  assert.match(PIN_LEAD, /opens the app next time if you kept your sign-in/);
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(gate, /description="Next time, your PIN opens the app"/);
  // The one sign-in screen's (the browser's button shares its box since 2026-12-09).
  assert.match(gate, /description=\{keepNote\(initialised\)\}/);
  assert.equal(gate.split("lead={PIN_LEAD}").length - 1, 2);
});

/* ---------------------------- Forgot password? says where it goes, and what follows (SI9) */

import { RESET_TIP, resetNote } from "./gateFace.ts";

test("Forgot password? says it opens the website in the browser", () => {
  assert.equal(RESET_TIP, "Opens sabamobela.com in your browser");
  assert.match(resetNote(false, "this PC"), /^sabamobela\.com opened in your browser/);
});

test("on a PC with a vault it says the next sign-in may ask for the recovery key, and only there", () => {
  // A browser sign-in after a reset can open the vault with the installation's copy, so it is
  // *may ask*, not *asks*.
  assert.match(resetNote(true, "this PC"), /this PC may ask once for the recovery key or your previous password/);
  assert.match(resetNote(true, "this site"), /this site may ask once/);
  assert.doesNotMatch(resetNote(false, "this PC"), /recovery key/);
});

test("the link carries the external mark and its tip, and says what happened once pressed", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function SignInScreen(")[1].split("\nfunction ")[0];
  assert.match(screen, /<Tooltip tip=\{RESET_TIP\}>/);
  assert.match(screen, /<Icon\.ExternalLink /);
  assert.match(screen, /resetNote\(initialised, place\)/);
});

/* ---------------------------- Enter and the email check, as the app's own words say (SI10) */

import { signinMissing } from "./gateFace.ts";

test("an address that is not an email is the app's own sentence, on the email field", () => {
  // The browser's own bubble used to stop these first, in the system's language.
  for (const typed of ["rakib", "rakib@", "@example.test", "ra kib@example.test"]) {
    assert.deepEqual(
      signinMissing(typed, "secret"),
      { text: "Enter the email address of your Saba MoBeLa account.", field: "email", tone: "bad" },
      typed,
    );
  }
});

test("Enter after the email moves to the password, with a word and no red", () => {
  assert.deepEqual(signinMissing("rakib@example.test", ""), {
    text: "Enter your password.",
    field: "password",
    tone: "info",
  });
});

test("nothing typed is said plainly, on the email field", () => {
  assert.deepEqual(signinMissing("", ""), {
    text: "Enter your email address and password.",
    field: "email",
    tone: "info",
  });
  assert.equal(signinMissing("", "secret").field, "email");
  assert.equal(signinMissing(" rakib@example.test ", "secret"), null);
});

test("the form leaves the checking to the app, and moves the caret to what is missing", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function SignInScreen(")[1].split("\nfunction ")[0];
  // `noValidate` on the first screen's form, under any comment that explains it.
  assert.match(screen, /<form\s+(?:\/\/[^\n]*\n\s*)*noValidate/);
  assert.match(screen, /signinMissing\(email, password\)/);
  assert.match(screen, /\(missing\.field === "password" \? passwordField : emailField\)\.current\?\.focus\(\)/);
  assert.match(screen, /inputRef=\{passwordField\}/);
});

/* ------------------------------- local mode: this PC checks its own sign-ins (D261) */

import { localFace, repeatProblem } from "./gateFace.ts";

test("in local mode the screen says who checks the sign-in, in none of the website's words", () => {
  for (const face of [localFace(false), localFace(true)]) {
    assert.match(face.note, /sign-in server is not answering/);
    assert.match(face.note, /local mode/);
    // No code comes, no team manager's switch decides, and the browser's way is not there.
    assert.doesNotMatch(`${face.lead} ${face.help}`, /authenticator|Admin Portal|your browser/);
    // The foot says when it ends, where the other says who switches access on.
    assert.notEqual(face.foot, ACCESS_SWITCH);
    assert.match(face.foot, /when the sign-in server answers again/);
  }
});

test("on a PC nobody has signed in on, the email and the password are being chosen", () => {
  const face = localFace(false);
  assert.equal(face.choosing, true);
  assert.match(face.lead, /^Choose the email and password/);
  // Which email keeps this PC theirs once the server is back.
  assert.match(face.note, /email of your Saba MoBeLa account/);
  // What this first sign-in makes, as the other first sign-in's help says it.
  assert.match(face.help, /recovery key/);
});

test("where somebody has, it is the email and password they use here, and no code", () => {
  const face = localFace(true);
  assert.equal(face.choosing, false);
  assert.match(face.note, /email and password you use on this PC/);
  assert.match(face.note, /No code is asked/);
  assert.doesNotMatch(face.help, /recovery key/);
});

test("a password chosen with nobody to check it is typed twice", () => {
  assert.equal(repeatProblem("Sunny-day-42", "Sunny-day-42"), null);
  assert.deepEqual(repeatProblem("Sunny-day-42", ""), {
    text: "Type the password again, so a slip of a key cannot lock you out.",
    tone: "info",
  });
  assert.deepEqual(repeatProblem("Sunny-day-42", "Sunny-day-24"), {
    text: "The two passwords are not the same.",
    tone: "bad",
  });
});

test("the sign-in screen draws local mode from those, and asks twice only of the first person", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function SignInScreen(")[1].split("\nfunction ")[0];
  // Whether it is on is the server's word, and which of the two faces is `users_exist`.
  assert.match(gate, /local=\{state\.local_mode === true \? localFace\(state\.users_exist\) : null\}/);
  assert.match(screen, /lead=\{local \? local\.lead : "Use your Saba MoBeLa account"\}/);
  assert.match(screen, /\{local\.note\}/);
  assert.match(screen, /footer=\{local \? <span>\{local\.foot\}<\/span> : <AccessFooter \/>\}/);
  // The second field, its check before anything is sent, and the caret sent to it.
  assert.match(screen, /\{local\?\.choosing \? \(\s*<Field label="Repeat password">/);
  assert.match(screen, /local\?\.choosing \? repeatProblem\(password, again\) : null/);
  assert.match(screen, /againField\.current\?\.focus\(\)/);
  // A password manager offers to make and keep one, where it would otherwise offer an old one.
  assert.match(screen, /autoComplete=\{local\?\.choosing \? "new-password" : "current-password"\}/);
  // The browser's way in is the website's: not promised for later while that is closed.
  assert.match(screen, /keepOffered && !initialised && !local \? \(/);
});

test("on a server the sign-in's help does not speak of this PC", () => {
  assert.match(signinHelp(false, "this site"), /first sign-in on this site makes its vault/);
  assert.match(signinHelp(false, "this PC"), /first sign-in on this PC makes its vault/);
});

const gateSource = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");

test("a malformed address is said on the email field, which turns red", () => {
  assert.match(gateSource, /<Field label="Email address" error=\{emailWrong\}>/);
  assert.match(gateSource, /const emailWrong = missingNow\?\.tone === "bad" && missingNow\.field === "email" \? missingNow\.text : null;/);
});

test("after a refusal no code changes, the way on is another account", () => {
  const screen = gateSource.slice(gateSource.indexOf('title="Enter your code"'), gateSource.indexOf('title="Sign in"'));
  assert.match(screen, /variant=\{final \? "secondary" : "primary"\}/, "Sign in is not the first button then");
  assert.match(screen, /disabled=\{final && !code\}/);
  assert.match(screen, /autoFocus=\{!final\}/);
  assert.match(screen, /<Button variant="primary" autoFocus onClick=\{useAnother\}>/);
});

test("the notice about a vault step that ended goes as a new sign-in begins", () => {
  assert.match(gateSource, /onBegin=\{\(\) => setVaultStep\(null\)\}/);
});

test("an owner asked about a key somebody else made can go on without answering for it", () => {
  const screen = gateSource.slice(gateSource.indexOf("function UnsavedKeyScreen"));
  assert.match(screen, /onLater/);
  assert.match(screen, /Not now/);
  assert.match(gateSource, /onLater=\{\(\) => setKeyAsked\(true\)\}/);
});
