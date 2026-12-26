import assert from "node:assert/strict";
import { test } from "node:test";

import { needsALook, rescanSaid, scanCaption, sharedSaid, stopSaid, stopTitle } from "./scanWords.ts";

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

test("a stopped copy says where the rest is, and that depends on whose files they were", () => {
  // Review I4: *the folder is untouched* was said of a delivery the app had unpacked itself
  // and removed with the stop. A delivery is kept now, on its card.
  const result = (source) => ({
    import_id: 7,
    copy_stopped: true,
    stopped: 0,
    finishing: 0,
    exit_checks: 0,
    source,
  });
  assert.match(stopSaid(result("folder")), /the folder is untouched\.$/);
  assert.match(stopSaid(result("delivery")), /the delivery is kept, back on its card above — Accept it again to import the rest\.$/);
  assert.doesNotMatch(stopSaid(result("delivery")), /folder is untouched/);
  assert.match(stopSaid(result("archive")), /the \.zip is untouched — import it again for the rest\.$/);
  // An answer from a server that does not say (an older one): the old sentence, not a blank.
  assert.match(stopSaid(result(undefined)), /the folder is untouched\.$/);
});

test("Scan again says what it queued, and what was waiting already", () => {
  const asked = (verify_queued, already_queued) =>
    rescanSaid({ verify_queued, already_queued, proxy_check: 1 });
  assert.deepEqual(asked(3, 0), { title: "Scan queued", body: "3 accounts will be checked again." });
  assert.deepEqual(asked(1, 2), {
    title: "Scan queued",
    body: "1 account will be checked again. 2 more are in the queue already.",
  });
  assert.deepEqual(asked(0, 3), {
    title: "Already being checked",
    body: "3 accounts still in the queue.",
  });
  assert.equal(asked(0, 0).title, "Nothing to check");
});

test("accounts another device is signed in to are said, and none is not", () => {
  assert.equal(sharedSaid(undefined), "");
  assert.equal(sharedSaid(scan({ shared: 0 })), "");
  assert.match(sharedSaid(scan({ shared: 1 })), /^1 account has another device signed in: somebody may be using it,/);
  assert.match(sharedSaid(scan({ shared: 11 })), /^11 accounts have another device signed in/);
});

test("a pair that names two numbers is one to look at, and an older answer has no such count", () => {
  const preview = { orphans: 1, incomplete: 2, unreadable: 3 };
  assert.equal(needsALook(preview), 6);
  assert.equal(needsALook({ ...preview, two_numbers: 4 }), 10);
});
