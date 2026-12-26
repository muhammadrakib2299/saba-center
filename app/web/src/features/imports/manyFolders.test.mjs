import assert from "node:assert/strict";
import { test } from "node:test";

import {
  FOLDERS_AT_MOST,
  askPrescanAgain,
  batchSaid,
  batchTotals,
  emptyGroupSaid,
  folderParts,
  foldersTyped,
  prescansKept,
  prescansLost,
  prescanSaid,
  prescansToGiveUp,
  queueRows,
  queueSaid,
  reportGroupCounts,
  rowsLeftOutSaid,
  tooManyFoldersSaid,
} from "./manyFolders.ts";

/* A delivery day is ten or twelve folders (D264). The box took one path, so each folder was
   typed, pre-scanned, imported and waited for before the next. What the page does with
   several at once is decided here, in plain functions, so it can be held to on Node. */

test("one folder a line, as they were typed", () => {
  assert.deepEqual(foldersTyped("D:\\in\\a\nD:\\in\\b\r\n  D:\\in\\c  \n"), [
    "D:\\in\\a",
    "D:\\in\\b",
    "D:\\in\\c",
  ]);
  assert.deepEqual(foldersTyped(""), []);
  assert.deepEqual(foldersTyped("  \n\n "), []);
  assert.deepEqual(foldersTyped("D:\\one"), ["D:\\one"]);
});

test("a path copied from Explorer comes in quotes, and loses them", () => {
  assert.deepEqual(foldersTyped('"D:\\in\\with space"\n"D:\\in\\b"'), ["D:\\in\\with space", "D:\\in\\b"]);
});

test("a folder named twice is one folder, the first as it was typed", () => {
  assert.deepEqual(foldersTyped("D:\\in\\a\nD:\\in\\b\nD:\\in\\a\\\nD:\\in\\a"), ["D:\\in\\a", "D:\\in\\b"]);
  // Letter case is the file system's to judge, not the page's: the server names a folder
  // that is already queued rather than queueing it twice.
  assert.deepEqual(foldersTyped("/srv/In\n/srv/in"), ["/srv/In", "/srv/in"]);
  assert.deepEqual(foldersTyped("D:\\\nD:\\"), ["D:\\"], "a drive's root keeps its slash");
});

/* ------------------------------------------------------------------ the queue */

const running = {
  import_id: 31,
  source_path: "D:\\in\\a",
  started_at: "2026-12-23T10:00:00Z",
  status: "running",
  task_id: 101,
  task_state: "leased",
  processed: 1200,
  total: 3334,
};
const queued = (task_id, source_path) => ({
  import_id: null,
  source_path,
  started_at: "2026-12-23T10:00:01Z",
  status: "queued",
  task_id,
  task_state: "pending",
  processed: null,
  total: null,
});

test("the queue reads in the order the folders will be taken", () => {
  // The server answers newest first; the lane takes the oldest first.
  const rows = queueRows([running, queued(104, "D:\\in\\d"), queued(103, "D:\\in\\c"), queued(102, "D:\\in\\b")]);
  assert.deepEqual(
    rows.map((row) => [row.taskId, row.state, row.place]),
    [
      [101, "running", null],
      [102, "queued", 1],
      [103, "queued", 2],
      [104, "queued", 3],
    ],
  );
  assert.equal(queueSaid(rows[0]), "Importing 1,200 of 3,334");
  assert.equal(queueSaid(rows[1]), "Next");
  assert.equal(queueSaid(rows[2]), "Waiting · 1 ahead");
  assert.equal(queueSaid(rows[3]), "Waiting · 2 ahead");
});

test("with nothing running, the first waiting is the next and says so", () => {
  const rows = queueRows([queued(8, "D:\\b"), queued(7, "D:\\a")]);
  assert.deepEqual(rows.map((row) => row.taskId), [7, 8]);
  assert.equal(queueSaid(rows[0]), "Next");
});

test("a run nothing is writing any more is not in the queue", () => {
  assert.deepEqual(queueRows([{ ...running, task_id: null, task_state: null }]), []);
  assert.deepEqual(queueRows(undefined), []);
});

test("a folder being opened, and one put back to wait, say what they are", () => {
  const starting = { ...queued(9, "D:\\x"), status: "starting", task_state: "leased" };
  const putBack = { ...running, task_state: "pending" };
  const unread = { ...running, processed: null, total: null };
  assert.equal(queueSaid(queueRows([starting])[0]), "Opening the folder");
  assert.equal(queueSaid(queueRows([putBack])[0]), "Waiting to go on · 1,200 of 3,334");
  assert.equal(queueSaid(queueRows([unread])[0]), "Reading the folder");
});

/* --------------------------------------------------------------- the pre-scan */

test("a pre-scan says how far it is", () => {
  assert.equal(prescanSaid({ stage: "waiting", done: 0, total: 0 }), "Waiting for another folder to be read");
  assert.equal(prescanSaid({ stage: "reading", done: 0, total: 0 }), "Listing the folder");
  assert.equal(prescanSaid({ stage: "reading", done: 1200, total: 40000 }), "Read 1,200 of 40,000 pairs");
  assert.equal(prescanSaid({ stage: "exits", done: 40000, total: 40000 }), "Trying the exits");
  assert.equal(prescanSaid({ stage: "done", done: 40000, total: 40000 }), "Read");
  assert.equal(prescanSaid(undefined), "Starting");
});

test("the rows left out are said, with what the counts are of", () => {
  assert.equal(rowsLeftOutSaid({ items: new Array(20).fill({}), items_left_out: 0 }), "");
  assert.equal(rowsLeftOutSaid({ items: new Array(20).fill({}) }), "", "an answer from before the field");
  assert.equal(
    rowsLeftOutSaid({ items: new Array(1000).fill({}), items_left_out: 39000 }),
    "Showing 1,000 of 40,000 rows, those that need attention first — the counts are of the whole folder",
  );
  // An import's report is cut the same way, and says what its own counts are of.
  assert.equal(
    rowsLeftOutSaid({ items: new Array(1000).fill({}), items_left_out: 39004 }, "import"),
    "Showing 1,000 of 40,004 rows, those that need attention first — the counts are of the whole import",
  );
});

test("the folders of a batch add up", () => {
  const done = (preview) => ({ input: "x", stage: "done", preview });
  const rows = [
    done({ found: 100, new: 90, duplicates: 8, orphans: 1, incomplete: 0, unreadable: 1, proxy_failing: 3 }),
    done({ found: 50, new: 50, duplicates: 0, orphans: 0, incomplete: 2, unreadable: 0, proxy_failing: 0 }),
    { input: "y", stage: "reading", preview: null },
    { input: "z", stage: "failed", preview: null, error: "That folder does not exist." },
  ];
  assert.deepEqual(batchTotals(rows), {
    folders: 4,
    read: 2,
    reading: 1,
    failed: 1,
    found: 150,
    new: 140,
    duplicates: 8,
    attention: 4,
  });
});

/* ------------------------------------------------------------- what was queued */

const item = (over = {}) => ({ source_path: "D:\\a", task: { id: 1 }, already_queued: false, error: null, ...over });

test("a batch says what was queued, what already was, and what could not be read", () => {
  assert.deepEqual(batchSaid({ queued: 12, refused: 0, items: new Array(12).fill(item()) }), {
    title: "12 folders queued",
    body: "Taken one after another, in the order given",
  });
  assert.deepEqual(batchSaid({ queued: 1, refused: 0, items: [item()] }), {
    title: "1 folder queued",
    body: "Taken one after another, in the order given",
  });
  assert.deepEqual(
    batchSaid({
      queued: 9,
      refused: 2,
      items: [...new Array(9).fill(item()), item({ already_queued: true }), item({ task: null, error: "x" }), item({ task: null, error: "y" })],
    }),
    {
      title: "9 folders queued",
      body: "1 already in the queue · 2 could not be read, and are back in the folder box with the reason",
    },
  );
  assert.deepEqual(batchSaid({ queued: 0, refused: 0, items: [item({ already_queued: true })] }), {
    title: "Already in the queue",
    body: "1 already in the queue",
  });
  assert.deepEqual(batchSaid({ queued: 0, refused: 1, items: [item({ task: null, error: "x" })] }), {
    title: "Nothing was queued",
    body: "1 could not be read, and is back in the folder box with the reason",
  });
});

/* Seen on the screen, 2026-12-23: twelve folders of one delivery differ in their last name,
   and a column that cuts a long path at its end showed twelve rows alike. A folder is shown
   by its own name, with where it is beneath, as History has always shown it. */

test("a folder is named by its last part, and where it is comes apart from it", () => {
  assert.deepEqual(folderParts("D:\\in\\2026-12-23\\Delivery-07"), {
    name: "Delivery-07",
    parent: "D:\\in\\2026-12-23",
  });
  assert.deepEqual(folderParts("/srv/in/Delivery-07/"), { name: "Delivery-07", parent: "/srv/in" });
  assert.deepEqual(folderParts("D:\\in\\batch.zip"), { name: "batch.zip", parent: "D:\\in" });
});

test("a folder with nothing above it is its own name", () => {
  assert.deepEqual(folderParts("D:\\"), { name: "D:", parent: "" });
  assert.deepEqual(folderParts("Delivery-07"), { name: "Delivery-07", parent: "" });
  assert.deepEqual(folderParts(""), { name: "", parent: "" });
});

/* Seen on the screen, 2026-12-23: a folder was pre-scanned and imported, the page was left and
   opened again while the import ran, and the panel drew the review of that folder once more:
   "1300 accounts ready to import · nothing copied yet", over an import of those 1300. What
   the tab keeps of a pre-scan is for finding it again while it is the thing on the panel. */

test("a pre-scan is kept for the tab while it is what the panel shows", () => {
  const asked = [{ input: "D:\\in\\a", id: "p1", error: null }];
  assert.deepEqual(prescansKept({ asked, text: "D:\\in\\a", taskId: null, importId: null }), {
    text: "D:\\in\\a",
    asked,
  });
  assert.equal(prescansKept({ asked: [], text: "", taskId: null, importId: null }), null);
});

test("once its import was started, the tab keeps none of it", () => {
  const asked = [{ input: "D:\\in\\a", id: "p1", error: null }];
  assert.equal(prescansKept({ asked, text: "D:\\in\\a", taskId: 7, importId: null }), null);
  assert.equal(prescansKept({ asked, text: "D:\\in\\a", taskId: null, importId: 3 }), null);
});

/* Found in review, 2026-12-23. */

test("more folders than one request takes are said before any is read", () => {
  // Sixty lines were pre-scanned, every one, and only then refused by the import.
  assert.equal(FOLDERS_AT_MOST, 50);
  assert.equal(tooManyFoldersSaid(1), null);
  assert.equal(tooManyFoldersSaid(50), null);
  assert.match(tooManyFoldersSaid(51), /^50 folders at most at a time — 51 are typed\. Take 1 out/);
  assert.match(tooManyFoldersSaid(60), /60 are typed\. Take 10 out/);
});

test("the pre-scans given up are the ones still being read", () => {
  const asked = [
    { input: "D:\\in\\a", id: "a" },
    { input: "D:\\in\\b", id: "b" },
    { input: "D:\\in\\gone", id: null }, // refused before it started: nothing to give up
    { input: "D:\\in\\c", id: "c" },
    { input: "D:\\in\\d", id: "d" },
  ];
  const stages = { a: "done", b: "reading", c: "failed" }; // d has not been asked about yet
  assert.deepEqual(prescansToGiveUp(asked, (id) => stages[id]), ["b", "d"]);
  assert.deepEqual(prescansToGiveUp([], () => undefined), []);
});

test("a pre-scan that could not be asked about is asked about again, a few times", () => {
  // One request that failed ended the row, while the server went on reading the folder.
  assert.equal(askPrescanAgain(0, 0), true); // the server did not answer
  assert.equal(askPrescanAgain(0, 500), true);
  assert.equal(askPrescanAgain(2, 502), true);
  assert.equal(askPrescanAgain(4, 500), false, "not for ever");
  // An answer that will not change is not asked for twice.
  assert.equal(askPrescanAgain(0, 404), false, "the server does not know it");
  assert.equal(askPrescanAgain(0, 403), false);
  assert.equal(askPrescanAgain(0, 401), false);
  assert.equal(askPrescanAgain(0, undefined), true);
});

test("pre-scans found again are let go only when the server knows none of them", () => {
  assert.equal(prescansLost(true, [true, true, true]), true, "the server was started again");
  // One of several forgotten: the rest are still the answer, and that one says why.
  assert.equal(prescansLost(true, [false, true, false]), false);
  assert.equal(prescansLost(true, []), false);
  assert.equal(prescansLost(false, [true, true]), false, "asked for on this page: its rows say");
});

test("the report's groups are counted of the whole import", () => {
  const report = {
    items: new Array(1000).fill({}),
    items_left_out: 39_000,
    imported: 39_500,
    duplicates_skipped: 300,
    quarantined: 200,
  };
  // 1,000 were refused afterwards; a page of them holds 200, and the tab read 200.
  assert.deepEqual(reportGroupCounts(report, 1000), {
    all: 40_000,
    imported: 38_500,
    duplicate: 300,
    quarantined: 200,
    refused: 1000,
  });
  assert.equal(reportGroupCounts({ ...report, imported: 3 }, 5).imported, 0);
});

test("a group whose rows are all among those left out says so", () => {
  assert.equal(emptyGroupSaid(0, 39_000, "import"), "Nothing in this group");
  assert.equal(emptyGroupSaid(12, 0, "import"), "Nothing in this group");
  assert.match(emptyGroupSaid(38_000, 39_000, "import"), /^None of these 38,000 is among the rows shown/);
  assert.match(emptyGroupSaid(38_000, 39_000, "import"), /spreadsheet/);
  assert.match(emptyGroupSaid(38_000, 39_000), /^None of these 38,000 is among the rows shown/);
  assert.doesNotMatch(emptyGroupSaid(38_000, 39_000), /spreadsheet/);
});

/* --------------------------------------------------------------- Stop, and Watch */

import { readFileSync } from "node:fs";
import { startEach } from "./manyFolders.ts";

test("Stop pressed while the folders are being asked about gives up what was asked, and asks no more", async () => {
  const asked = [];
  const givenUp = [];
  let wanted = true;
  const started = await startEach(["a", "b", "c"], {
    start: async (input) => {
      asked.push(input);
      if (input === "b") wanted = false; // pressed while this request is on its way
      return { id: `id-${input}` };
    },
    giveUp: async (id) => void givenUp.push(id),
    wanted: () => wanted,
    onError: () => assert.fail("nothing was refused"),
  });
  assert.equal(started, null, "nobody is waiting for the answer any more");
  assert.deepEqual(asked, ["a", "b"]);
  assert.deepEqual(givenUp, ["id-a", "id-b"]);
});

test("each folder is asked about in the order typed, and one refused keeps its place", async () => {
  const started = await startEach(["a", "b"], {
    start: async (input) => {
      if (input === "a") throw new Error("no such folder");
      return { id: "id-b" };
    },
    giveUp: async () => assert.fail("nothing to give up"),
    wanted: () => true,
    onError: (error) => error.message,
  });
  assert.deepEqual(
    started.map(({ input, id, error }) => ({ input, id, error })),
    [
      { input: "a", id: null, error: "no such folder" },
      { input: "b", id: "id-b", error: null },
    ],
  );
});

test("Watch gives the folder box back as it was typed", () => {
  const hook = readFileSync(new URL("./useImportRun.ts", import.meta.url), "utf8");
  const track = hook.slice(hook.indexOf("const track = useCallback"), hook.indexOf("const cancel = useMutation"));
  assert.match(track, /typedBefore\.current \?\?= path;/);
  assert.match(hook, /setPath\(typedBefore\.current \?\? ""\);/);
});
