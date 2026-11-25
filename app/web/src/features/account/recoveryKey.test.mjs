import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  AFTER_DOWNLOAD,
  RECOVERY_FILE,
  RECOVERY_NOTE,
  afterPrint,
  closingTheKeyDialog,
  keyDialogDismissible,
  recoveryFileText,
  recoveryWords,
} from "./recoveryKey.ts";

const KEY = "ABCDE-FGHJK-LMNPQ-RSTUV-WXYZ2-34567";
const MADE = new Date("2026-11-25T09:30:00.000Z");

/* ------------------------------------------------------------ the file and the printout (A11) */

test("the downloaded file says what it is, when it was made, and to keep it offline", () => {
  const text = recoveryFileText(KEY, MADE, "en-GB");
  const lines = text.split("\r\n");

  assert.equal(lines[0], "Saba Center — recovery key");
  // The key on a line of its own, as it is on the screen: nothing to cut out of a sentence.
  assert.ok(lines.includes(KEY));
  assert.ok(lines.includes(RECOVERY_NOTE));
  assert.ok(lines.includes("Made 25 November 2026."));
  assert.match(text, /Keep it offline/);
  assert.match(text, /away from the PC it opens/);
  // A file is the copy most likely to be left where the key must not stay.
  assert.match(text, /If this file is on that PC, move it/);
  assert.match(text, /delete it there/);
  // Notepad's line ends, and a last line that ends.
  assert.ok(text.endsWith("\r\n"));
  assert.ok(!text.replaceAll("\r\n", "").includes("\n"));
});

test("the printout says the same, without the line about a file", () => {
  const words = recoveryWords(KEY, MADE, "en-GB");

  assert.equal(words.heading, "Saba Center — recovery key");
  assert.equal(words.key, KEY);
  assert.ok(words.about.includes(RECOVERY_NOTE));
  assert.ok(words.about.includes("Made 25 November 2026."));
  assert.ok(words.about.some((line) => line.startsWith("Keep it offline")));
  assert.ok(!words.about.some((line) => line.includes("this file")));
});

/* -------------------------------------------------- what Download and Print say they did (A11) */

test("after a download the screen names the file and says to move it off the PC", () => {
  assert.equal(RECOVERY_FILE, "saba-center-recovery-key.txt");
  assert.match(AFTER_DOWNLOAD, /saba-center-recovery-key\.txt/);
  assert.match(AFTER_DOWNLOAD, /USB stick/);
  assert.match(AFTER_DOWNLOAD, /delete/);
});

test("Print says whether a print window opened, and what to do when none did", () => {
  assert.match(afterPrint(true), /paper/);
  const none = afterPrint(false);
  assert.match(none, /did not open/);
  // The way on, not just the failure: the two other ways to keep it.
  assert.match(none, /Copy/);
  assert.match(none, /download/);
});

/* ------------------------------------------------------ a new key's dialog (A4, D127, D239) */

test("a stray click or Escape cannot close a new key's dialog before it is said saved", () => {
  // Before anything is made, closing is Cancel.
  assert.equal(keyDialogDismissible({ made: false, saved: false, making: false }), true);
  // The key is on screen and the one before already opens nothing.
  assert.equal(keyDialogDismissible({ made: true, saved: false, making: false }), false);
  // Ticked: closing now is saying so.
  assert.equal(keyDialogDismissible({ made: true, saved: true, making: false }), true);
  // While it is being made, the answer would arrive to no dialog, and the key with it.
  assert.equal(keyDialogDismissible({ made: false, saved: false, making: true }), false);
});

test("the ✕ asks before throwing away a key nobody said was saved", () => {
  assert.equal(closingTheKeyDialog({ made: false, saved: false, making: false }), "close");
  assert.equal(closingTheKeyDialog({ made: false, saved: false, making: true }), "nothing");
  assert.equal(closingTheKeyDialog({ made: true, saved: false, making: false }), "confirm");
  assert.equal(closingTheKeyDialog({ made: true, saved: true, making: false }), "say-saved");
});

test("the first run and a new key offer the same three ways to keep it", () => {
  // TSX, which `node --test` does not run: read the source, as overlayWiring.test.mjs does.
  const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
  for (const name of ["Gate.tsx", "VaultKeyCard.tsx"]) {
    assert.match(read(name), /<RecoveryKeyBox\b/, `${name} draws the key in the shared box`);
  }
  const box = read("RecoveryKeyBox.tsx");
  for (const label of ['label="Copy"', 'label="Download"', 'label="Print"']) {
    assert.ok(box.includes(label), `the box offers ${label}`);
  }
});
