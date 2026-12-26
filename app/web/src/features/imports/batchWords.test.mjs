/* What the Imports page says a batch came to (D270).

   The owner, 2026-12-26, over a batch of 50: *41 admitted, 30 sellable now, 5 cloud password, 9
   refused*, with Inventory showing 34. The figures were right and were not parts of one thing: the
   5 and the 30 are inside the 41, 6 were named by nothing, and the 34 is every batch together. */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  STEPS,
  batchResult,
  folderNotes,
  foldersToImport,
  passwordWords,
  previewNotes,
  previewParts,
  signInWords,
  stepOf,
  whereTheyAre,
  worthOffering,
} from "./batchWords.ts";

const scan = (over = {}) => ({
  total: 50,
  rejected: 9,
  sellable: 30,
  admitted: 41,
  twofa_waiting: 5,
  twofa_reset: 5,
  outcomes: { alive: 30, needs_2fa: 5, dead: 9, unreachable: 6 },
  availability: { sellable: 30, locked_2fa: 5, quarantined: 9, unverified: 6 },
  ...over,
});
const figures = (parts) => Object.fromEntries(parts.map((part) => [part.key, part.value]));
const sum = (parts) => parts.reduce((all, part) => all + part.value, 0);

test("the owner's batch: every account is in one part, and the parts add up", () => {
  const parts = whereTheyAre(scan());
  assert.deepEqual(figures(parts), { sale: 30, twofa: 5, unproved: 6, dead: 9 });
  assert.equal(sum(parts), 50);
});

test("what was sold, held or set aside since has its own part", () => {
  const parts = whereTheyAre(
    scan({ availability: { sellable: 20, sold: 8, offered: 1, held: 3, locked_2fa: 5, quarantined: 11, unverified: 2 } }),
  );
  assert.deepEqual(figures(parts), { sale: 20, twofa: 5, unproved: 2, held: 4, sold: 8, aside: 2, dead: 9 });
  assert.equal(sum(parts), 50);
});

test("a number waiting on its reset is in 2FA Waiting wherever its row is kept, and not in *set aside* too", () => {
  // One kept as `locked_2fa` and four as set aside until a date: Inventory's tab shows all five.
  const parts = whereTheyAre(
    scan({ availability: { sellable: 30, locked_2fa: 1, quarantined: 13, unverified: 6 } }),
  );
  assert.deepEqual(figures(parts), { sale: 30, twofa: 5, unproved: 6, dead: 9 });
});

test("nothing yet is no parts, and no part is ever less than nothing", () => {
  assert.deepEqual(whereTheyAre(undefined), []);
  assert.ok(whereTheyAre(scan({ total: 40 })).every((part) => part.value > 0));
});

test("a history row says what was kept, what was not, and what was here before", () => {
  const row = { found_pairs: 50, admitted: 41, duplicates_skipped: 0, refused: 9, quarantined: 0 };
  assert.deepEqual(figures(batchResult(row)), { kept: 41, dead: 9 });
  assert.deepEqual(figures(batchResult({ ...row, admitted: 30, duplicates_skipped: 8, refused: 5 })), {
    kept: 30,
    held: 8,
    dead: 5,
    gone: 7,
  });
  assert.equal(sum(batchResult({ ...row, admitted: 30, duplicates_skipped: 8, refused: 5 })), 50);
});

test("a pair held aside for a person is not *no longer here*", () => {
  const row = { found_pairs: 6, admitted: 3, duplicates_skipped: 1, refused: 0, quarantined: 2 };
  assert.deepEqual(figures(batchResult(row)), { kept: 3, held: 1, aside: 2 });
  // Held aside twice over is still no more than the folder held.
  assert.equal(sum(batchResult({ ...row, admitted: 5 })), 6);
});

test("*signs in* is said only of the accounts that were asked", () => {
  const all = (over) => scan({ total: 5, rejected: 0, admitted: 5, twofa_waiting: 0, twofa_reset: 0, ...over });
  const sellable = all({ outcomes: { alive: 5 }, availability: { sellable: 5 } });
  assert.equal(signInWords(sellable), "Every account signs in.");
  assert.equal(passwordWords(sellable), "");

  // Five saved at the password wall, and nobody dialled one of them.
  const wall = all({ twofa_waiting: 5, outcomes: { needs_2fa: 5 }, availability: { locked_2fa: 5 } });
  assert.equal(signInWords(wall), "");
  assert.equal(passwordWords(wall), "5 wait in 2FA Waiting for a cloud password that is not here.");

  const some = all({ twofa_waiting: 2, twofa_reset: 1, outcomes: { alive: 3, needs_2fa: 2 } });
  assert.equal(signInWords({ ...some, availability: { sellable: 3, locked_2fa: 2 } }), "4 sign in.");
  assert.equal(
    passwordWords(some),
    "1 has a cloud password: its 7-day reset is queued. 1 waits in 2FA Waiting for a cloud password that is not here.",
  );

  const bought = all({ outcomes: { alive: 4, sold_before: 1 }, availability: { sellable: 4, quarantined: 1 } });
  assert.equal(signInWords(bought), "4 sign in.");

  const unproved = all({ outcomes: { alive: 3, unreachable: 2 }, availability: { sellable: 3, unverified: 2 } });
  assert.equal(signInWords(unproved), "2 have not been proved to sign in yet: Scan again asks.");
  assert.equal(signInWords(undefined), "", "nothing has been asked yet");
});

test("four steps: the review is the pre-scan's answer, not a step of its own", () => {
  assert.deepEqual([...STEPS], ["Folder", "Pre-scan", "Import", "Health scan"]);
  assert.deepEqual(
    ["source", "prescan", "review", "importing", "health", "done"].map(stepOf),
    [0, 1, 1, 2, 3, 4],
  );
});

test("a folder of several says in one line what a person has to know", () => {
  const preview = {
    duplicates: 1300, orphans: 1, two_numbers: 0, incomplete: 1, unreadable: 0, legacy: 0,
    proxy_failing: 3, twofa_protected: 0, twofa_wall: 0, twofa_timer: 0, warnings: [],
  };
  assert.deepEqual(folderNotes(preview), [
    { text: "1,300 already held", tone: "neutral" },
    { text: "2 need a look", tone: "warn" },
    { text: "3 with an exit not answering", tone: "bad" },
  ]);
  assert.deepEqual(folderNotes({ ...preview, duplicates: 0, orphans: 0, incomplete: 0, proxy_failing: 0 }), []);
});

test("one folder's notes are a line each, the worst first, and none for a zero", () => {
  const none = {
    new: 41, duplicates: 0, orphans: 0, two_numbers: 0, incomplete: 0, unreadable: 0, legacy: 0,
    proxy_failing: 0, exits: 0, exits_tried: 0, twofa_protected: 0, twofa_wall: 0, twofa_timer: 0,
    twofa_reregister: 0, resolves_orphans: 0, warnings: [],
  };
  assert.deepEqual(previewNotes(none), []);
  const notes = previewNotes({
    ...none, proxy_failing: 1300, exits: 200, exits_tried: 48, incomplete: 1, twofa_protected: 5, warnings: ["As it came."],
  });
  assert.deepEqual(notes.map((note) => note.tone), ["bad", "bad", "warn", "warn"]);
  assert.equal(notes[0].text, "1,300 have an exit that is not answering (48 of 200 exits tried)");
  assert.equal(notes[1].text, "1 has no API credentials and is held aside");
  assert.equal(notes[2].text, "5 have a cloud password: they wait in 2FA Waiting for the 7-day reset");
  assert.equal(notes[3].text, "As it came.");
  assert.deepEqual(figures(previewParts({ ...none, duplicates: 8, orphans: 1 })), { new: 41, held: 8, look: 1 });
});

test("a folder with nothing in it is said, and is not made a batch of", () => {
  const nothing = {
    found: 0, new: 0, duplicates: 0, orphans: 0, two_numbers: 0, incomplete: 0, unreadable: 0,
    proxy_failing: 0, warnings: [],
  };
  const row = (input, over, stage = "done") => ({ input, stage, preview: over && { ...nothing, ...over } });
  assert.deepEqual(folderNotes(nothing), [{ text: "no account files", tone: "warn" }]);
  assert.deepEqual(
    foldersToImport([
      row("new", { found: 9, new: 9 }),
      row("empty", {}),
      // Taken all the same: a pair here already may carry a newer file, and half a pair is kept aside.
      row("held", { found: 4, duplicates: 4 }),
      row("half", { orphans: 1 }),
      row("unread", null, "failed"),
    ]),
    ["new", "held", "half"],
  );
});

test("a folder of folders is not offered as a recent one, unless it was imported", () => {
  const folder = (name, pairs, imported_as = null) => ({ name, pairs, imported_as });
  const offered = worthOffering([folder("26 December", 50), folder("December", 0), folder("old", 0, 3)]);
  assert.deepEqual(offered.map((one) => one.name), ["26 December", "old"]);
});

const read = (name) => readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
/** The headers a table shows until somebody asks for more. */
const shownHeaders = (source) =>
  [...source.matchAll(/header: "([^"]+)",((?:(?!header: ")[\s\S])*)/g)]
    .filter(([, , rest]) => !/defaultHidden: true/.test(rest.slice(0, 700)))
    .map(([, header]) => header);

test("the history opens on five columns, Batch ID first", () => {
  assert.deepEqual(shownHeaders(read("ImportHistory.tsx")), ["Batch ID", "Imported", "Folder", "Accounts", "Result"]);
});

test("the review and the report open on three, and the deliveries on four", () => {
  assert.deepEqual(shownHeaders(read("PreviewReview.tsx")), ["Account", "Result", "Exit"]);
  assert.deepEqual(shownHeaders(read("ImportReportModal.tsx")), ["Account", "Result", "Note"]);
  assert.deepEqual(shownHeaders(read("DeliveriesHistory.tsx")), ["From", "Accounts", "Received", "State"]);
});
