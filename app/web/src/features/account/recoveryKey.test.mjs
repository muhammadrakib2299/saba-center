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
  const text = recoveryFileText(KEY, MADE, "en-GB", "UTC");
  const lines = text.split("\r\n");

  assert.equal(lines[0], "Saba Center — recovery key");
  // The key on a line of its own, as it is on the screen: nothing to cut out of a sentence.
  assert.ok(lines.includes(KEY));
  assert.ok(lines.includes(RECOVERY_NOTE));
  assert.ok(lines.includes("Made 25 November 2026 at 09:30 UTC."));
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
  const words = recoveryWords(KEY, MADE, "en-GB", "UTC");

  assert.equal(words.heading, "Saba Center — recovery key");
  assert.equal(words.key, KEY);
  assert.ok(words.about.includes(RECOVERY_NOTE));
  assert.ok(words.about.includes("Made 25 November 2026 at 09:30 UTC."));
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

test("a key file it could not read or write is said apart from a folder (rev:copy-rewrap-2)", () => {
  const lines = whatTheOldKeyStillOpens(
    {
      backups_rewrapped: 2,
      backups_left: ["E:\\tgsell-backups", "C:\\data\\backups\\key-20261201-0400.json"],
    },
    "this PC",
  );
  assert.equal(
    lines[1],
    "Not reached, so still opening with the old key: E:\\tgsell-backups. Make a new key again once it is back.",
  );
  assert.equal(
    lines[2],
    "Could not be read or written, so still opening with the old key: C:\\data\\backups\\key-20261201-0400.json. Check that it is not read-only or open in another program and make a new key again, or delete it with the backup it belongs to.",
  );
  assert.equal(lines.filter((line) => line.includes("once it is back")).length, 1);
});

test("and it says plainly what nothing here can reach: a copy taken off before", () => {
  // The fact the person replacing a key that was seen needs: such a copy opens with the old key,
  // and the data key it gives opens today's data as well (D127's limit).
  for (const place of ["this PC", "this site"]) {
    const last = whatTheOldKeyStillOpens({ backups_rewrapped: 5, backups_left: [] }, place).at(-1);
    // A server's backups are not carried off on a USB stick.
    const such = place === "this PC" ? ", such as the backup folder on a USB stick," : "";
    assert.equal(
      last,
      `A copy taken off ${place} before now${such} still opens with the old key, and what it opens would open today's data too. If the old key was seen, delete those copies.`,
    );
  }
});

test("the dialog draws those lines, not the sentence that said only a backup still opens", () => {
  const card = readFileSync(new URL("./VaultKeyCard.tsx", import.meta.url), "utf8");
  assert.match(card, /setOldKey\(whatTheOldKeyStillOpens\(answer, place\)\)/);
  assert.match(card, /\{oldKey\.map\(\(line\) =>/);
  assert.doesNotMatch(card, /a backup made before now still\s+opens with the old one/);
});

/* -------------------------------- which key: to the minute, the server's moment (D244) */

import { madeAtMinute, madeAtOf } from "./recoveryKey.ts";

test("the file and the printout say the minute the server made the key, with its time zone", () => {
  assert.equal(madeAtMinute(MADE, "en-GB", "Asia/Dhaka"), "25 November 2026 at 15:30 GMT+6");
  // Two keys of one day read as two.
  const later = new Date("2026-11-25T09:47:00.000Z");
  assert.notDeepEqual(recoveryWords(KEY, MADE, "en-GB", "UTC").about, recoveryWords(KEY, later, "en-GB", "UTC").about);
  // The server's moment, read as it came; a moment that cannot be read is not made up.
  assert.equal(madeAtOf("2026-11-25T09:30:00.000Z")?.getTime(), MADE.getTime());
  assert.equal(madeAtOf(null), null);
  assert.equal(madeAtOf("not a moment"), null);
  assert.ok(!recoveryWords(KEY, null).about.some((line) => line.startsWith("Made")));
});

test("the box hands the server's moment to the file and the printout, never the moment of the click", () => {
  const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
  const box = read("RecoveryKeyBox.tsx");
  assert.match(box, /downloadRecoveryKey\(recoveryKey, madeAt\)/);
  assert.match(box, /printRecoveryKey\(recoveryKey, madeAt\)/);
  const helpers = read("recoveryKey.ts");
  assert.doesNotMatch(helpers, /recoveryFileText\(recoveryKey, new Date\(\)\)/);
  assert.doesNotMatch(helpers, /recoveryWords\(recoveryKey, new Date\(\)\)/);
  assert.match(read("Gate.tsx"), /<RecoveryKeyBox recoveryKey=\{recoveryKey\} madeAt=\{madeAt\} \/>/);
  assert.match(read("VaultKeyCard.tsx"), /<RecoveryKeyBox recoveryKey=\{made\.key\} madeAt=\{made\.madeAt\} \/>/);
});

/* ------------------------------- saved is said of the key on screen, and what a refusal does */

import { KEY_REPLACED, keyInAnswer, savedRefusal } from "./recoveryKey.ts";

test("a sign-in's answer gives the key with the moment it was made", () => {
  assert.deepEqual(keyInAnswer({ recovery_key: KEY, recovery_key_made_at: "2026-11-25T09:30:00.000Z" }), {
    key: KEY,
    madeAt: "2026-11-25T09:30:00.000Z",
  });
  // A server that sent only the session's moment: that one, which is the same key's.
  assert.equal(keyInAnswer({ recovery_key: KEY, recovery_key_unsaved: "2026-11-25T09:30:00.000Z" }).madeAt, "2026-11-25T09:30:00.000Z");
  assert.equal(keyInAnswer({ recovery_key: null }), null);
  assert.equal(keyInAnswer({}), null);
});

test("a refused saved: signed out drops the screen, a newer key says so, anything else is said", () => {
  assert.deepEqual(savedRefusal({ status: 401, code: "auth.required" }), { kind: "signed-out" });
  assert.deepEqual(savedRefusal({ status: 409, code: "vault.recovery_key_replaced", detail: "x" }), {
    kind: "replaced",
    text: KEY_REPLACED,
  });
  assert.match(KEY_REPLACED, /no longer opens the vault/);
  assert.deepEqual(savedRefusal({ status: 500, detail: "The database is busy." }), {
    kind: "error",
    text: "The database is busy.",
  });
  assert.equal(savedRefusal(undefined).kind, "error");
});

test("Continue says saved of the key it shows, and a refusal goes through savedRefusal", () => {
  const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
  const gate = read("Gate.tsx");
  const screen = gate.split("export function RecoveryKeyScreen")[1].split("\nfunction ")[0];
  // The server call, of this key: reverting to a Continue that only drops the screen fails here.
  assert.match(screen, /mutationFn: \(\) => api\.recoveryKeySaved\(madeAt/);
  assert.match(screen, /done\.mutate\(\)/);
  assert.match(screen, /onSuccess: \(next: Session\) => onDone\(next\)/);
  // A 401 drops the screen; a newer key is said, and Continue then goes on.
  assert.match(screen, /savedRefusal\(/);
  assert.match(screen, /refusal\.kind === "signed-out"\) \{\s*onDone\(null\);/);
  assert.match(screen, /if \(replaced\) \{[^}]*onDone\(null\);/);
  // The first run hands the screen the moment from the answer that carried the key.
  assert.match(gate, /madeAt=\{recoveryKey\.madeAt\}/);
  assert.match(gate, /const made = keyInAnswer\(result\);/);
});

test("the gate's two answers to an unsaved key are said of the key it names", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  const screen = gate.split("function UnsavedKeyScreen(")[1].split("\nfunction ")[0];
  assert.match(screen, /mutationFn: \(\) => api\.recoveryKeySaved\(madeAt/);
  assert.match(screen, /mutationFn: \(\) => api\.newRecoveryKey\(password\)/);
  assert.match(screen, /onMade\(\{\s+key: answer\.recovery_key,\s+madeAt: answer\.made_at,/);
  // *I saved that one* cannot be pressed while a new key is being made.
  assert.match(screen, /disabled=\{make\.isPending\}/);
});

test("a new key's dialog says saved of its own key, and cannot be dismissed while it holds one", () => {
  const card = readFileSync(new URL("./VaultKeyCard.tsx", import.meta.url), "utf8");
  assert.match(card, /api\.recoveryKeySaved\(made\?\.madeAt/);
  assert.match(card, /api\.recoveryKeySaved\(unsaved/);
  // Both faces of the dialog: what may close it is the pure rule's, and the ✕ goes through close.
  assert.equal(card.split("dismissible={keyDialogDismissible(where)}").length - 1, 2);
  assert.equal(card.split("onClose={close}").length - 1, 2);
});

/* ------------------------------------------- a key on screen is held there (A1, SI3) */

import { UNSAVED_KEY_FLAG, holdTheKeyOnScreen } from "./recoveryKey.ts";

function aPage() {
  const listeners = new Map();
  return {
    page: { body: { dataset: {} } },
    win: {
      addEventListener: (type, listener) => listeners.set(type, listener),
      removeEventListener: (type, listener) => {
        if (listeners.get(type) === listener) listeners.delete(type);
      },
    },
    listeners,
  };
}

test("a key on screen marks the page for the installed window's Exit, and asks nothing there", () => {
  const { page, win, listeners } = aPage();
  const letGo = holdTheKeyOnScreen(page, win, false);
  assert.equal(page.body.dataset[UNSAVED_KEY_FLAG], "1");
  assert.equal(UNSAVED_KEY_FLAG, "unsavedKey", "document.body.dataset.unsavedKey, as the shell reads it");
  // In the installed window a beforeunload that asks is answered by nobody and cancels Exit.
  assert.equal(listeners.has("beforeunload"), false);
  letGo();
  assert.equal(page.body.dataset[UNSAVED_KEY_FLAG], undefined);
});

test("on a server, a tab closed on the key asks first, and stops asking once it is said saved", () => {
  const { page, win, listeners } = aPage();
  const letGo = holdTheKeyOnScreen(page, win, true);
  const ask = listeners.get("beforeunload");
  assert.ok(ask, "a closed tab dropped the key without a word");
  let prevented = false;
  const event = { preventDefault: () => (prevented = true), returnValue: undefined };
  ask(event);
  assert.equal(prevented, true);
  assert.equal(event.returnValue, "");
  letGo();
  assert.equal(listeners.has("beforeunload"), false);
  assert.equal(page.body.dataset[UNSAVED_KEY_FLAG], undefined);
});

test("both screens that show a key hold it while it is there", () => {
  const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
  const screen = read("Gate.tsx").split("export function RecoveryKeyScreen")[1].split("\nfunction ")[0];
  assert.match(screen, /useEffect\(\(\) => holdTheKeyOnScreen\(document, window, onAServer\), \[onAServer\]\)/);
  assert.match(read("Gate.tsx"), /onAServer=\{state\.on_a_server === true\}/);
  assert.match(read("VaultKeyCard.tsx"), /showing \? holdTheKeyOnScreen\(document, window, onAServer\) : undefined/);
});

test("an update's copy that could not be rewrapped is said apart, with what to do, not 'once it is back'", async () => {
  const { whatTheOldKeyStillOpens, isAnUpdateCopy } = await import("./recoveryKey.ts");
  const copy = "C:\\Users\\pat\\AppData\\Local\\Saba Center\\data\\app.pre-a1b2c3.db";
  const lines = whatTheOldKeyStillOpens(
    { backups_rewrapped: 3, backups_left: ["E:\\backups", copy] },
    "this PC",
  );

  assert.equal(isAnUpdateCopy(copy), true);
  assert.equal(isAnUpdateCopy("/srv/data/app.pre-a1b2c3.db"), true);
  assert.equal(isAnUpdateCopy("the copy kept before the last update"), true);
  // What a start stopped half way leaves (the security audit of 2026-12-26).
  assert.equal(isAnUpdateCopy("D:\\data\\app.pre-a1b2c3.before.db.part"), true);
  assert.equal(isAnUpdateCopy("E:\\backups"), false);
  assert.match(lines[1], /^Not reached, so still opening with the old key: E:\\backups\. /);
  assert.doesNotMatch(lines[1], /app\.pre-/);
  assert.match(lines[2], /^Could not be brought under the new key/);
  assert.match(lines[2], /app\.pre-a1b2c3\.db/);
  assert.match(lines[2], /delete it\.$/);
  assert.doesNotMatch(lines[2], /once it is back/);
});

test("a database file that still holds the old row is said, with what to do", () => {
  const lines = (more) => whatTheOldKeyStillOpens({ backups_rewrapped: 0, backups_left: [], ...more }, "this PC").join(" ");
  assert.doesNotMatch(lines({ old_row_wiped: true }), /busy/);
  assert.doesNotMatch(lines({}), /busy/, "an older server says nothing of it");
  assert.match(lines({ old_row_wiped: false }), /database was busy/);
  assert.match(lines({ old_row_wiped: false }), /Make a new key again/);
});

test("a key made at the gate says what the old one still opens, as the dialog does", () => {
  const gate = readFileSync(new URL("./Gate.tsx", import.meta.url), "utf8");
  assert.match(gate, /oldKey: whatTheOldKeyStillOpens\(answer, place\)/);
  assert.match(gate, /oldKey\.map\(/);
});

test("after Print the screen claims only what the page can know", () => {
  assert.doesNotMatch(afterPrint(true), /^Printed\. /);
  assert.match(afterPrint(true), /Check the paper/);
});

test("backups nothing could be done with are not a folder that comes back", () => {
  const said = whatTheOldKeyStillOpens({ backups_left: ["the backup folder"] }, "this PC").join(" ");
  assert.doesNotMatch(said, /once it is back/);
  assert.match(said, /The backups here could not be brought under the new key/);
});
