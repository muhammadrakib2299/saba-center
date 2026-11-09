import assert from "node:assert/strict";
import { test } from "node:test";

import { scanCaption, stopSaid, stopTitle } from "./scanWords.ts";

const scan = (over = {}) => ({
  import_id: 7,
  total: 10,
  checked: 4,
  pending: 6,
  retrying: 0,
  admitted: 10,
  rejected: 0,
  sellable: 3,
  outcomes: {},
  proxies: [],
  duplicates: 0,
  quarantined: 0,
  twofa_wall: 0,
  stopped: 0,
  availability: {},
  readiness: null,
  verification_skipped: false,
  done: false,
  ...over,
});

test("the caption counts progress, and says apart what a stop withdrew", () => {
  assert.equal(scanCaption(undefined), "starting");
  assert.equal(scanCaption(scan()), "4 of 10 checked · 6 waiting");
  assert.equal(scanCaption(scan({ retrying: 2 })), "4 of 10 checked · 2 getting a fresh exit");
  assert.equal(scanCaption(scan({ done: true, pending: 0, checked: 10 })), "10 of 10 checked");
  // After a stop the dials still counted as pending are the ones in flight: finishing, not waiting.
  assert.equal(
    scanCaption(scan({ stopped: 5, pending: 1 })),
    "4 of 10 checked · 1 finishing · 5 not dialled — stopped",
  );
  assert.equal(
    scanCaption(scan({ stopped: 5, pending: 0, checked: 5, done: true })),
    "5 of 10 checked · 5 not dialled — stopped",
  );
  assert.equal(scanCaption(scan({ verification_skipped: true })), "Verification skipped");
});

test("the stop toast says what stopped, what finishes, and what to press", () => {
  const result = (over = {}) => ({
    import_id: 7,
    copy_stopped: false,
    stopped: 0,
    finishing: 0,
    exit_checks: 0,
    ...over,
  });
  assert.equal(stopTitle(result()), "Nothing to stop");
  assert.equal(stopSaid(result()), "Nothing was still running — this import had already finished.");

  assert.equal(stopTitle(result({ stopped: 3, finishing: 1 })), "Stopping");
  assert.equal(
    stopSaid(result({ stopped: 3, finishing: 1 })),
    "3 dials withdrawn before running. 1 already dialling finishes and records its verdict. Scan again asks for the rest.",
  );
  assert.equal(
    stopSaid(result({ stopped: 1, finishing: 2 })),
    "1 dial withdrawn before running. 2 already dialling finish and record their verdicts. Scan again asks for the rest.",
  );
  // A stop during the copy: nothing of the scan was queued yet, and nothing is promised for it.
  assert.equal(
    stopSaid(result({ copy_stopped: true })),
    "The copy stops after the pair it is on — what was copied stays, unverified; the folder is untouched.",
  );
});
