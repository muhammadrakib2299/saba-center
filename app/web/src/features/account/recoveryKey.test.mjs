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

/* ------------------------------------------------------ a new key's dialog (A4, D127, D244) */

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

/* ------------------------------------------------- Continue before the tick (A2) */

import { SAVED_LABEL, TICK_FIRST } from "./recoveryKey.ts";

test("Continue pressed before the tick names the box in its own words", () => {
  assert.equal(SAVED_LABEL, "I saved it somewhere safe");
  assert.ok(TICK_FIRST.includes(`"${SAVED_LABEL}"`));
  assert.match(TICK_FIRST, /not shown again/);
});

test("both screens' boxes are that box, and the first run's Continue is never a dead button", () => {
  const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
  for (const name of ["Gate.tsx", "VaultKeyCard.tsx"]) {
    assert.match(read(name), /label=\{SAVED_LABEL\}/, `${name} labels its box with SAVED_LABEL`);
  }
  const screen = read("Gate.tsx").split("export function RecoveryKeyScreen")[1].split("\nfunction ")[0];
  // `disabled` swallows the click and says nothing; `aria-disabled` looks it and still hears it.
  assert.doesNotMatch(screen, /disabled=\{!saved\}/);
  assert.match(screen, /aria-disabled=\{!saved/);
  assert.match(screen, /setError\(TICK_FIRST\)/);
});

/* ------------------------------------- what the key before a new one still opens (A3, D245) */

import { whatTheOldKeyStillOpens } from "./recoveryKey.ts";

test("a new key's dialog says the old one opens neither the vault nor the backups here", () => {
  const lines = whatTheOldKeyStillOpens({ backups_rewrapped: 72, backups_left: [] }, "this PC");
  assert.equal(lines[0], "Shown once. The old key no longer opens this vault, or the 72 backups on this PC.");
  assert.equal(
    whatTheOldKeyStillOpens({ backups_rewrapped: 1, backups_left: [] }, "this PC")[0],
    "Shown once. The old key no longer opens this vault, or the backup on this PC.",
  );
  // No backups yet: nothing about them is claimed.
  assert.equal(
    whatTheOldKeyStillOpens({ backups_rewrapped: 0, backups_left: [] }, "this PC")[0],
    "Shown once. The old key no longer opens this vault.",
  );
  assert.equal(lines.length, 2);
});

test("it names what it could not reach, which still opens with the old key", () => {
  const lines = whatTheOldKeyStillOpens(
    { backups_rewrapped: 3, backups_left: ["E:\\tgsell-backups"] },
    "this PC",
  );
  assert.equal(
    lines[1],
    "Not reached, so still opening with the old key: E:\\tgsell-backups. Make a new key again once it is back.",
  );
  assert.match(
    whatTheOldKeyStillOpens({ backups_left: ["E:\\a", "F:\\b"] }, "this PC")[1],
    /: E:\\a, F:\\b\. Make a new key again once they are back\.$/,
  );
});

test("a copy kept before an update that the new key missed is to be deleted, not waited for", () => {
  // The copy an update keeps of the database (D241) was named with the backup folders not
  // reached, and told to come back: a copy that cannot be read never does, and the person made
  // new key after new key. What ends it is deleting the copy, once the update has been checked
  // (the review of 7e4d52a8). The server names copies apart from folders (`copies_left`).
  const copy = "C:\\Users\\pat\\AppData\\Local\\TG Sell Automations\\data\\app.pre-e6a3b9c2d4f1.db";
  const lines = whatTheOldKeyStillOpens(
    { backups_rewrapped: 3, backups_left: [], copies_left: [copy] },
    "this PC",
  );
  assert.equal(
    lines[1],
    `Still opening with the old key: ${copy}, the copy of the data kept before the last update, which could not be brought under the new one. Check that the update went well, then delete it.`,
  );
  assert.equal(lines.length, 3);
  assert.doesNotMatch(lines.join(" "), /once it is back/);

  // A folder not reached is still waited for, and said apart, before the copy.
  const both = whatTheOldKeyStillOpens(
    { backups_left: ["E:\\tgsell-backups"], copies_left: [copy, `${copy}2`] },
    "this PC",
  );
  assert.match(both[1], /^Not reached, so still opening with the old key: E:\\tgsell-backups\. Make a new key/);
  assert.match(both[2], /the copies of the data kept before the last update, which could not be brought under the new one\. Check that the update went well, then delete them\.$/);
});

test("and it says plainly what nothing here can reach: a copy taken off before", () => {
  // The fact the person replacing a key that was seen needs: such a copy opens with the old key,
  // and the data key it gives opens today's data as well (D127's limit).
  for (const place of ["this PC", "this site"]) {
    const last = whatTheOldKeyStillOpens({ backups_rewrapped: 5, backups_left: [] }, place).at(-1);
    assert.equal(
      last,
      `A copy taken off ${place} before now, such as the backup folder on a USB stick, still opens with the old key, and what it opens would open today's data too. If the old key was seen, delete those copies.`,
    );
  }
});

test("the dialog draws those lines, not the sentence that said only a backup still opens", () => {
  const card = readFileSync(new URL("./VaultKeyCard.tsx", import.meta.url), "utf8");
  assert.match(card, /setOldKey\(whatTheOldKeyStillOpens\(answer, place\)\)/);
  assert.match(card, /\{oldKey\.map\(\(line\) =>/);
  assert.doesNotMatch(card, /a backup made before now still\s+opens with the old one/);
});
