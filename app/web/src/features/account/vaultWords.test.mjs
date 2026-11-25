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
  assert.match(dialog, /The next sign-in with a password opens it again\./);
  assert.match(dialog, /<strong>Everyone<\/strong> is signed out/);
});

test("on a PC it says what else the lock ends: the kept sign-ins and signing in through the browser", () => {
  const dialog = withoutComments(lockDialog());
  assert.match(dialog, /Anyone kept signed in on this PC signs in in full next time/);
  assert.match(dialog, /signing in\s+through the browser works again only after a sign-in with a password/);
  // A server keeps neither (D208 and D210 are a PC's), so it is not told either.
  assert.match(dialog, /\{onAServer \? null : \(/);
});
