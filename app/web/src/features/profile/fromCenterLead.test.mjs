import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { fromCenterLead } from "./fromCenterLead.ts";

test("until center has answered once, the panel says that it is looking", () => {
  assert.equal(
    fromCenterLead({ asked: false, brought: 0, localMode: false }),
    "Looking for the Telegram and proxy accounts you connected on center…",
  );
});

test("an answer with nothing new in it is said in one line", () => {
  assert.equal(
    fromCenterLead({ asked: true, brought: 0, localMode: false }),
    "Everything you connected on center is connected here too.",
  );
});

test("what a pass brought is its own list, with no line above it", () => {
  assert.equal(fromCenterLead({ asked: true, brought: 2, localMode: false }), null);
  assert.equal(fromCenterLead({ asked: true, brought: 2, localMode: true }), null);
});

test("in local mode it does not go on looking for a server that gives no answer (D261)", () => {
  // 2026-12-22: the first screen after a sign-in in local mode said "Looking…" for as long as it
  // was left open. Center is the server that is closed; there is nothing to wait for.
  const said = fromCenterLead({ asked: false, brought: 0, localMode: true });
  assert.match(said, /not answering/);
  assert.match(said, /nothing can be brought from center now/);
  assert.match(said, /Connect your accounts here/);
  assert.doesNotMatch(said, /Looking/);
});

test("the panel draws those words, and offers no check that cannot work", () => {
  const panel = readFileSync(new URL("./FromCenter.tsx", import.meta.url), "utf8");
  assert.match(panel, /const localMode = useLocalMode\(\);/);
  assert.match(panel, /fromCenterLead\(\{ asked, brought: entries\.length, localMode \}\)/);
  assert.match(panel, /\{lead !== null \? \(\s*<p>\{lead\}<\/p>/);
  assert.match(panel, /\{localMode \? null : \(\s*<Button variant="link"/);
  // The words live in one place.
  assert.doesNotMatch(panel, /Looking for the Telegram/);
});

test("whether it is local mode is the session's word", () => {
  const session = readFileSync(new URL("../account/session.ts", import.meta.url), "utf8");
  assert.match(
    session,
    /export function useLocalMode\(\): boolean \{\s*return useSession\(\)\.data\?\.local_mode === true;\s*\}/,
  );
});
