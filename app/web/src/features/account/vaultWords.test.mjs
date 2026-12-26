/* The vault's words, where a person reads them (the vault review's A6 and A7, 2026-11-25). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

/** TSX, which `node --test` does not run: read the source, as recoveryKey.test.mjs does. */
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

/** The words a file draws, without its comments: what a person can read, and what they cannot. */
function withoutComments(source) {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/\{\s*\/\*[\s\S]*?\*\/\s*\}/g, "")
    .split("\n")
    .filter((line) => !line.trim().startsWith("//"))
    .join("\n");
}

/* --------------------------------------------------------------- Lock the vault? (A6) */

/** The dialog's own lines in App.tsx: from its title to its *Cancel*. */
function lockDialog() {
  const app = read("../../App.tsx");
  const start = app.indexOf('title="Lock the vault?"');
  assert.ok(start > 0, "App.tsx draws the Lock the vault? dialog");
  return app.slice(start, app.indexOf("onCancel=", start));
}

test("Lock the vault? says a password opens it again, not a key nobody types any more", () => {
  const dialog = withoutComments(lockDialog());
  // Nobody has typed a vault key to get in since D112: a first-time owner read that locking needs
  // a key they know only as the recovery key, and may never lock, or lock and think they are stuck.
  assert.doesNotMatch(dialog, /vault key/i);
  assert.match(dialog, /An owner's next sign-in with their password opens it again\./);
  assert.match(dialog, /<strong>Everyone<\/strong> is signed out/);
});

test("on a PC it says what else the lock ends: the kept sign-ins and signing in through the browser", () => {
  const dialog = withoutComments(lockDialog());
  assert.match(dialog, /Anyone kept signed in on this PC signs in in full next time/);
  assert.match(dialog, /<em>Sign in with Saba MoBeLa<\/em> works again only after a sign-in with a password/);
  // A server keeps neither (D208 and D210 are a PC's), so it is not told either.
  assert.match(dialog, /\{onAServer \? null : \(/);
});

/* --------------------------------------------------------- one name for the secret (A7) */

/** Every file whose words name the secret to a person: the first run and the vault step, My
 *  account's card and dialog, the lock dialog and the rail, Activity and Login activity, and the
 *  backup's two settings panels. */
const SCREENS = [
  "Gate.tsx",
  "VaultKeyCard.tsx",
  "AccountPage.tsx",
  "LoginEventsTable.tsx",
  "../activity/ActivityPage.tsx",
  "../settings/SettingsPage.tsx",
  "../settings/SiteSettings.tsx",
  "../../App.tsx",
];

test("every screen calls the secret the recovery key, as the first run that hands it over does", () => {
  // The person saved a *recovery key* on Save your recovery key, and had to recognise it again as
  // Make a new vault key in My account, New vault key made in Activity and the vault key in the
  // lock dialog. Comments may still say where the old name came from; the words drawn may not.
  for (const name of SCREENS) {
    assert.doesNotMatch(withoutComments(read(`./${name}`)), /vault[ -]key/i, name);
  }
});

test("My account's card, its dialog and the activity rows say recovery key", () => {
  const card = read("./VaultKeyCard.tsx");
  assert.match(card, /<Panel title="Recovery key"/);
  assert.match(card, />Make a new recovery key</);
  assert.match(card, /title="Make a new recovery key"/);
  assert.match(card, /title="Your new recovery key"/);

  const activity = read("../activity/ActivityPage.tsx");
  assert.match(activity, /"vault\.unlock_failed": "Wrong recovery key or previous password"/);
  assert.match(activity, /"vault\.recovery_key_replaced": "New recovery key made"/);
  assert.match(activity, /"vault\.recovery_key_saved": "Recovery key said saved"/);
  assert.match(read("./LoginEventsTable.tsx"), /bad_passphrase: "wrong recovery key or previous password"/);
});

test("the backup panels say what opens a backup: the recovery key or an owner's password", () => {
  for (const name of ["../settings/SettingsPage.tsx", "../settings/SiteSettings.tsx"]) {
    const words = withoutComments(read(`./${name}`)).replace(/\s+/g, " ");
    assert.match(words, /open with the recovery key or an owner's password/, name);
  }
});

/* --------------------------------------------- a password asked for again is counted (A10) */

test("every screen that asks for the password again draws the session after a refusal", () => {
  // The try that reaches the limit locks the screen or ends the session (auth.prove_password_again).
  // Each screen reads the session again at once, so the lock screen or the sign-in form is what
  // the person sees next, not a dialog that can no longer do anything.
  const onErrors = (source, call) =>
    source
      .split(call)
      .slice(1)
      .map((after) => after.split("onError:")[1].split("\n  });")[0]);
  const asks = [
    ["./VaultKeyCard.tsx", "api.newRecoveryKey(password)"],
    ["./ScreenLock.tsx", "api.setScreenPin(password, pin)"],
    ["./Gate.tsx", "api.setScreenPin(password, pin)"],
    ["./Gate.tsx", "api.newRecoveryKey(password)"],
  ];
  for (const [name, call] of asks) {
    const handlers = onErrors(read(name), call);
    assert.ok(handlers.length > 0, `${name} calls ${call}`);
    for (const handler of handlers) {
      assert.match(handler, /invalidateQueries\(\{ queryKey: \["session"\] \}\)/, `${name}: ${call}`);
    }
  }
  assert.match(read("./LoginEventsTable.tsx"), /password_tries_exhausted: "too many wrong passwords"/);
});

test("Lock the vault says who opens it again, and names the button as it is drawn", () => {
  const app = read("../../App.tsx");
  assert.doesNotMatch(app, /The next sign-in with a password opens it again/);
  assert.match(app, /An owner's next sign-in with their password opens it again/);
  assert.match(app, /Sign in with Saba MoBeLa/);
});
