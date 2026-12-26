import assert from "node:assert/strict";
import { test } from "node:test";

import { readFileSync, readdirSync } from "node:fs";

import { bytes, dayLabel, duration, momentLabel, pcTime, timeLabel } from "./format.ts";

test("bytes", () => {
  assert.equal(bytes(null), "—");
  assert.equal(bytes(512), "512 B");
  assert.equal(bytes(1536), "1.5 KB");
  assert.equal(bytes(2_097_152), "2.0 MB");
});

test("duration", () => {
  assert.equal(duration(45), "45s");
  assert.equal(duration(180), "3 min");
  assert.equal(duration(5400), "1.5 hours");
  assert.equal(duration(172800), "2 days");
});

test("shortReason keeps the fact and drops the advice and the name already on screen", async () => {
  const { shortReason } = await import("./format.ts");
  const buyer = "TG-LioN | API";
  assert.equal(shortReason("live runs are off for TG-LioN | API — turn them on from the Buyers page", [buyer]), "Live runs are off");
  assert.equal(shortReason("TG-LioN | API is full for KG", [buyer]), "Full for KG");
  assert.equal(shortReason("No buyer pays for this country.", []), "No buyer pays for this country");
  assert.equal(shortReason("Telegram refuses this on a frozen account; put it back first", []), "Telegram refuses this on a frozen account");
  assert.equal(shortReason("", []), "");
});

test("shortReason drops an internal error code in brackets", async () => {
  const { shortReason } = await import("./format.ts");
  assert.equal(
    shortReason("The session was signed out from another device (AUTH_KEY_UNREGISTERED)"),
    "The session was signed out from another device",
  );
  assert.equal(shortReason("Buyer refused (spam)"), "Buyer refused (spam)");
});

test("shortReason stops at the first sentence, but not inside a price", async () => {
  const { shortReason } = await import("./format.ts");
  assert.equal(shortReason("6 task(s) failed past their retries. Latest: conversation_scan"), "6 task(s) failed past their retries");
  assert.equal(shortReason("No fresh list from BOT - STAR. Routing refuses a price older than the window"), "No fresh list from BOT - STAR");
  assert.equal(shortReason("4 sale(s) worth $3.05 are inside the window"), "4 sale(s) worth $3.05 are inside the window");
});

/* `todo.md` §53, 16: one moment was written in three ways, one of them in UTC. */
test("a moment is the day and the time this PC shows, in one way", () => {
  const at = new Date(2026, 11, 26, 9, 5).toISOString();
  assert.equal(momentLabel(at), "26 Dec 2026, 09:05");
  assert.equal(momentLabel(at), `${dayLabel(at)}, ${timeLabel(at)}`);
  assert.equal(momentLabel(null), "—");
  assert.equal(momentLabel("not a date"), "—");
});

test("a time the server wrote in UTC is said in this PC's time", () => {
  const here = (iso) => momentLabel(iso);
  const now = Date.parse("2026-12-26T12:00:00Z");
  assert.equal(
    pcTime("this session can sign it out from 2026-12-27 14:05 UTC", now),
    `this session can sign it out from ${here("2026-12-27T14:05:00Z")}`,
  );
  assert.equal(pcTime("cleared 2026-12-20 08:00Z", now), `cleared ${here("2026-12-20T08:00:00Z")}`);
  assert.equal(
    pcTime("Telegram asked this number to wait until 26 Dec 21:40 UTC. That is not the exit's fault", now),
    `Telegram asked this number to wait until ${here("2026-12-26T21:40:00Z")}. That is not the exit's fault`,
  );
  // The short form has no year: it is the nearest one.
  assert.equal(pcTime("until 02 Jan 03:00Z", now), `until ${here("2027-01-02T03:00:00Z")}`);
  assert.equal(pcTime("nothing to say", now), "nothing to say");
  assert.equal(pcTime("at 14:05 UTC", now), "at 14:05 UTC", "no day, so nothing to work it out from");
});

test("no screen writes a date in a way of its own", () => {
  const src = new URL("../", import.meta.url);
  const own = [];
  for (const name of readdirSync(src, { recursive: true })) {
    const path = String(name).replaceAll("\\", "/");
    if (!/\.tsx?$/.test(path)) continue;
    const text = readFileSync(new URL(path, src), "utf8");
    for (const [found] of text.matchAll(/(?:new Date\([^;\n]*?\)|\b(?:then|until|when|date))\.toLocaleString\((?:"en-GB")?\)/g))
      own.push(`${path}: ${found}`);
  }
  assert.deepEqual(own, []);
});
