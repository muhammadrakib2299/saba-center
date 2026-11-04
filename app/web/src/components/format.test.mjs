import assert from "node:assert/strict";
import { test } from "node:test";

import { bytes, duration } from "./format.ts";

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
